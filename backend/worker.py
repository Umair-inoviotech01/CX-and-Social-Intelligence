"""Background worker that consumes pgmq jobs through psycopg."""

from __future__ import annotations

import logging
import time
from typing import Any, Callable

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.config import get_settings
from app.connectors import get_connector
from app.org_scope import OrgScopeError, require_org_id

QUEUE_NAME = "jobs"
VISIBILITY_TIMEOUT_SECONDS = 30
RETRY_DELAY_SECONDS = 5
MAX_ATTEMPTS = 5
POLL_INTERVAL_SECONDS = 2
READ_BATCH_SIZE = 1

logger = logging.getLogger("worker")

JobHandler = Callable[[psycopg.Connection, dict[str, Any]], None]


def connect(database_url: str | None = None) -> psycopg.Connection:
    url = database_url or get_settings().database_url
    if not url:
        raise RuntimeError("DATABASE_URL is required to run the worker")
    if "sslmode=" not in url:
        url = f"{url}{'&' if '?' in url else '?'}sslmode=require"
    return psycopg.connect(url, row_factory=dict_row)


def read_jobs(
    conn: psycopg.Connection,
    *,
    visibility_timeout: int = VISIBILITY_TIMEOUT_SECONDS,
    qty: int = READ_BATCH_SIZE,
) -> list[dict[str, Any]]:
    with conn.cursor() as cur:
        cur.execute(
            "select msg_id, read_ct, message from pgmq.read(%s, %s, %s)",
            (QUEUE_NAME, visibility_timeout, qty),
        )
        rows = cur.fetchall()
    conn.commit()
    return list(rows)


def archive_job(conn: psycopg.Connection, msg_id: int) -> None:
    with conn.cursor() as cur:
        cur.execute("select pgmq.archive(%s, %s)", (QUEUE_NAME, msg_id))
    conn.commit()


def retry_job(conn: psycopg.Connection, msg_id: int) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "select msg_id from pgmq.set_vt(%s, %s, %s)",
            (QUEUE_NAME, msg_id, RETRY_DELAY_SECONDS),
        )
    conn.commit()


def _payload(job: dict[str, Any]) -> dict[str, Any]:
    message = job.get("message") or {}
    if isinstance(message, str):
        raise ValueError("job message must be a JSON object")
    return dict(message)


def _require_job_ids(payload: dict[str, Any]) -> tuple[str, int, int]:
    org_id = require_org_id(
        None if payload.get("org_id") is None else str(payload.get("org_id"))
    )
    source_id = payload.get("source_id")
    sync_run_id = payload.get("sync_run_id")
    if source_id is None or sync_run_id is None:
        raise ValueError("source_id and sync_run_id are required")
    return org_id, int(source_id), int(sync_run_id)


def mark_sync_run_running(
    conn: psycopg.Connection,
    *,
    org_id: str,
    sync_run_id: int,
) -> None:
    scoped_org_id = require_org_id(org_id)
    with conn.cursor() as cur:
        cur.execute(
            """
            update public.sync_runs
            set status = 'running',
                error = null
            where id = %s
              and org_id = %s
            """,
            (sync_run_id, scoped_org_id),
        )
        if cur.rowcount != 1:
            raise RuntimeError("sync run not found for org_id")
    conn.commit()


def mark_sync_run_succeeded(
    conn: psycopg.Connection,
    *,
    org_id: str,
    sync_run_id: int,
) -> None:
    scoped_org_id = require_org_id(org_id)
    with conn.cursor() as cur:
        cur.execute(
            """
            update public.sync_runs
            set status = 'succeeded',
                error = null,
                finished_at = now()
            where id = %s
              and org_id = %s
            """,
            (sync_run_id, scoped_org_id),
        )
        if cur.rowcount != 1:
            raise RuntimeError("sync run not found for org_id")
    conn.commit()


def mark_sync_run_failed(
    conn: psycopg.Connection,
    *,
    org_id: str,
    sync_run_id: int,
    error: str,
) -> None:
    scoped_org_id = require_org_id(org_id)
    with conn.cursor() as cur:
        cur.execute(
            """
            update public.sync_runs
            set status = 'failed',
                error = %s,
                finished_at = now()
            where id = %s
              and org_id = %s
            """,
            (error, sync_run_id, scoped_org_id),
        )
        if cur.rowcount != 1:
            raise RuntimeError("sync run not found for org_id")
    conn.commit()


def record_sync_run_error(
    conn: psycopg.Connection,
    *,
    org_id: str,
    sync_run_id: int,
    error: str,
) -> None:
    scoped_org_id = require_org_id(org_id)
    with conn.cursor() as cur:
        cur.execute(
            """
            update public.sync_runs
            set error = %s
            where id = %s
              and org_id = %s
            """,
            (error, sync_run_id, scoped_org_id),
        )
    conn.commit()


def handle_job(conn: psycopg.Connection, job: dict[str, Any]) -> None:
    payload = _payload(job)
    org_id, source_id, sync_run_id = _require_job_ids(payload)
    mark_sync_run_running(conn, org_id=org_id, sync_run_id=sync_run_id)

    with conn.cursor() as cur:
        cur.execute(
            """
            select id, type, query, cursor
            from public.sources
            where id = %s
              and org_id = %s
            """,
            (source_id, org_id),
        )
        source = cur.fetchone()
    if source is None:
        raise RuntimeError("source not found for org_id")

    connector = get_connector(source["type"])
    items, next_cursor = connector.fetch(source["query"], source["cursor"])
    inserted = _store_mentions(
        conn,
        org_id=org_id,
        source_id=source_id,
        items=items,
    )
    _save_source_cursor(
        conn,
        org_id=org_id,
        source_id=source_id,
        cursor=next_cursor,
    )
    _update_sync_run_counts(
        conn,
        org_id=org_id,
        sync_run_id=sync_run_id,
        fetched=len(items),
        inserted=inserted,
    )
    mark_sync_run_succeeded(conn, org_id=org_id, sync_run_id=sync_run_id)


def _store_mentions(
    conn: psycopg.Connection,
    *,
    org_id: str,
    source_id: int,
    items: list[dict[str, Any]],
) -> int:
    scoped_org_id = require_org_id(org_id)
    inserted = 0
    with conn.cursor() as cur:
        for item in items:
            cur.execute(
                """
                insert into public.mentions (
                    org_id, source_id, external_id, author, body, published_at, url
                )
                values (%s, %s, %s, %s, %s, %s, %s)
                on conflict (org_id, source_id, external_id) do nothing
                """,
                (
                    scoped_org_id,
                    source_id,
                    item["external_id"],
                    item.get("author"),
                    item.get("body"),
                    item.get("published_at"),
                    item.get("url"),
                ),
            )
            inserted += cur.rowcount
    conn.commit()
    return inserted


def _save_source_cursor(
    conn: psycopg.Connection,
    *,
    org_id: str,
    source_id: int,
    cursor: str | None,
) -> None:
    scoped_org_id = require_org_id(org_id)
    with conn.cursor() as cur:
        cur.execute(
            """
            update public.sources
            set cursor = %s,
                updated_at = now()
            where id = %s
              and org_id = %s
            """,
            (cursor, source_id, scoped_org_id),
        )
        if cur.rowcount != 1:
            raise RuntimeError("source not found for org_id")
    conn.commit()


def _update_sync_run_counts(
    conn: psycopg.Connection,
    *,
    org_id: str,
    sync_run_id: int,
    fetched: int,
    inserted: int,
) -> None:
    scoped_org_id = require_org_id(org_id)
    with conn.cursor() as cur:
        cur.execute(
            """
            update public.sync_runs
            set fetched = %s,
                inserted = %s
            where id = %s
              and org_id = %s
            """,
            (fetched, inserted, sync_run_id, scoped_org_id),
        )
        if cur.rowcount != 1:
            raise RuntimeError("sync run not found for org_id")
    conn.commit()


def process_job(
    conn: psycopg.Connection,
    job: dict[str, Any],
    handler: JobHandler = handle_job,
) -> str:
    msg_id = int(job["msg_id"])
    read_ct = int(job["read_ct"])
    payload = {}
    org_id = None
    sync_run_id = None

    try:
        payload = _payload(job)
        org_id, _, sync_run_id = _require_job_ids(payload)
        handler(conn, job)
    except Exception as exc:
        error = str(exc)
        logger.warning("job %s failed on attempt %s: %s", msg_id, read_ct, error)
        if org_id and sync_run_id is not None:
            try:
                if read_ct >= MAX_ATTEMPTS:
                    mark_sync_run_failed(
                        conn,
                        org_id=org_id,
                        sync_run_id=sync_run_id,
                        error=error,
                    )
                else:
                    record_sync_run_error(
                        conn,
                        org_id=org_id,
                        sync_run_id=sync_run_id,
                        error=error,
                    )
            except (OrgScopeError, RuntimeError):
                logger.exception("could not update sync run for job %s", msg_id)

        if read_ct >= MAX_ATTEMPTS:
            archive_job(conn, msg_id)
            return "failed"
        retry_job(conn, msg_id)
        return "retry"

    archive_job(conn, msg_id)
    return "succeeded"


def run_once(
    conn: psycopg.Connection,
    handler: JobHandler = handle_job,
) -> list[str]:
    results = []
    for job in read_jobs(conn):
        results.append(process_job(conn, job, handler=handler))
    return results


def run_forever(handler: JobHandler = handle_job) -> None:
    logging.basicConfig(level=logging.INFO)
    with connect() as conn:
        logger.info("worker started for queue %s", QUEUE_NAME)
        while True:
            results = run_once(conn, handler=handler)
            if not results:
                time.sleep(POLL_INTERVAL_SECONDS)


def enqueue_job(conn: psycopg.Connection, payload: dict[str, Any]) -> int:
    org_id, source_id, sync_run_id = _require_job_ids(payload)
    message = {
        "org_id": org_id,
        "source_id": source_id,
        "sync_run_id": sync_run_id,
    }
    with conn.cursor() as cur:
        cur.execute(
            "select pgmq.send(%s, %s) as msg_id",
            (QUEUE_NAME, Jsonb(message)),
        )
        row = cur.fetchone()
    conn.commit()
    return int(row["msg_id"])


if __name__ == "__main__":
    run_forever()
