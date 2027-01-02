"""Background worker that consumes pgmq jobs through psycopg."""

from __future__ import annotations

import json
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
VISIBILITY_TIMEOUT_SECONDS = 300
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


def _is_webhook_job(payload: dict[str, Any]) -> bool:
    return str(payload.get("type") or "").strip().lower() == "webhook"


def _is_gbp_job(payload: dict[str, Any]) -> bool:
    return str(payload.get("type") or "").strip().lower() == "gbp"


def _is_listing_publish_job(payload: dict[str, Any]) -> bool:
    return str(payload.get("type") or "").strip().lower() == "listing_publish"


def _is_media_analysis_job(payload: dict[str, Any]) -> bool:
    return str(payload.get("type") or "").strip().lower() == "media_analysis"


def _is_tag_mentions_job(payload: dict[str, Any]) -> bool:
    return str(payload.get("type") or "").strip().lower() == "tag_mentions"


def _is_extract_themes_job(payload: dict[str, Any]) -> bool:
    return str(payload.get("type") or "").strip().lower() == "extract_themes"


def _require_listing_publish_ids(payload: dict[str, Any]) -> tuple[str, int]:
    org_id = require_org_id(
        None if payload.get("org_id") is None else str(payload.get("org_id"))
    )
    change_id = payload.get("change_id")
    if change_id is None:
        raise ValueError("change_id is required")
    return org_id, int(change_id)


def _require_tag_mentions_org_id(payload: dict[str, Any]) -> str:
    return require_org_id(
        None if payload.get("org_id") is None else str(payload.get("org_id"))
    )


def _require_extract_themes_org_id(payload: dict[str, Any]) -> str:
    return require_org_id(
        None if payload.get("org_id") is None else str(payload.get("org_id"))
    )


def _require_media_analysis_ids(payload: dict[str, Any]) -> tuple[str, int]:
    org_id = require_org_id(
        None if payload.get("org_id") is None else str(payload.get("org_id"))
    )
    asset_id = payload.get("asset_id")
    if asset_id is None:
        raise ValueError("asset_id is required")
    return org_id, int(asset_id)


def _require_gbp_job_ids(payload: dict[str, Any]) -> tuple[str, int]:
    org_id = require_org_id(
        None if payload.get("org_id") is None else str(payload.get("org_id"))
    )
    sync_run_id = payload.get("sync_run_id")
    if sync_run_id is None:
        raise ValueError("sync_run_id is required")
    return org_id, int(sync_run_id)


def handle_webhook_job(conn: psycopg.Connection, payload: dict[str, Any]) -> None:
    org_id = require_org_id(
        None if payload.get("org_id") is None else str(payload.get("org_id"))
    )
    webhook_event_id = payload.get("webhook_event_id")
    if webhook_event_id is None:
        raise ValueError("webhook_event_id is required")

    with conn.cursor() as cur:
        cur.execute(
            """
            select id, org_id, provider, event_id
            from public.webhook_events
            where id = %s
              and org_id = %s
            """,
            (int(webhook_event_id), org_id),
        )
        event = cur.fetchone()
    if event is None:
        raise RuntimeError("webhook event not found for org_id")


def handle_listing_publish_job(conn: psycopg.Connection, payload: dict[str, Any]) -> None:
    from app.gbp.changes import publish_listing_change

    org_id, change_id = _require_listing_publish_ids(payload)
    publish_listing_change(conn, org_id=org_id, change_id=change_id)


def mark_listing_change_failed(
    conn: psycopg.Connection,
    *,
    org_id: str,
    change_id: int,
) -> None:
    scoped_org_id = require_org_id(org_id)
    with conn.cursor() as cur:
        cur.execute(
            """
            update public.listing_changes
            set status = 'failed',
                updated_at = now()
            where id = %s
              and org_id = %s
              and status = 'approved'
            """,
            (change_id, scoped_org_id),
        )
    conn.commit()


def handle_media_analysis_job(conn: psycopg.Connection, payload: dict[str, Any]) -> None:
    from app.media_analysis import analyze_media_asset

    org_id, asset_id = _require_media_analysis_ids(payload)
    analyze_media_asset(org_id=org_id, asset_id=asset_id)
    from app.alerts import evaluate_org_alerts
    from app.tags import apply_org_tag_rules
    from app.theme_store import extract_org_themes

    apply_org_tag_rules(org_id=org_id)
    extract_org_themes(org_id=org_id)
    evaluate_org_alerts(org_id=org_id)


def handle_tag_mentions_job(conn: psycopg.Connection, payload: dict[str, Any]) -> None:
    from app.tags import apply_org_tag_rules

    org_id = _require_tag_mentions_org_id(payload)
    apply_org_tag_rules(org_id=org_id)


def handle_extract_themes_job(conn: psycopg.Connection, payload: dict[str, Any]) -> None:
    from app.theme_store import extract_org_themes

    org_id = _require_extract_themes_org_id(payload)
    extract_org_themes(org_id=org_id)


def mark_media_analysis_failed(
    conn: psycopg.Connection,
    *,
    org_id: str,
    asset_id: int,
    error: str,
) -> None:
    scoped_org_id = require_org_id(org_id)
    with conn.cursor() as cur:
        cur.execute(
            """
            update public.media_assets
            set status = 'failed',
                error = %s,
                updated_at = now()
            where id = %s
              and org_id = %s
            """,
            (error, asset_id, scoped_org_id),
        )
    conn.commit()


def handle_gbp_job(conn: psycopg.Connection, payload: dict[str, Any]) -> None:
    from app.gbp.sync import sync_gbp_data

    org_id, sync_run_id = _require_gbp_job_ids(payload)
    mark_sync_run_running(conn, org_id=org_id, sync_run_id=sync_run_id)
    fetched, inserted = sync_gbp_data(conn, org_id=org_id)
    with conn.cursor() as cur:
        cur.execute(
            """
            update public.sync_runs
            set fetched = %s,
                inserted = %s
            where id = %s
              and org_id = %s
            """,
            (fetched, inserted, sync_run_id, org_id),
        )
        if cur.rowcount != 1:
            raise RuntimeError("sync run not found for org_id")
    conn.commit()
    mark_sync_run_succeeded(conn, org_id=org_id, sync_run_id=sync_run_id)


def handle_job(conn: psycopg.Connection, job: dict[str, Any]) -> None:
    payload = _payload(job)
    if _is_webhook_job(payload):
        handle_webhook_job(conn, payload)
        return
    if _is_gbp_job(payload):
        handle_gbp_job(conn, payload)
        return
    if _is_listing_publish_job(payload):
        handle_listing_publish_job(conn, payload)
        return
    if _is_media_analysis_job(payload):
        handle_media_analysis_job(conn, payload)
        return
    if _is_tag_mentions_job(payload):
        handle_tag_mentions_job(conn, payload)
        return
    if _is_extract_themes_job(payload):
        handle_extract_themes_job(conn, payload)
        return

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
    _persist_items_and_cursor(
        conn,
        org_id=org_id,
        source_id=source_id,
        sync_run_id=sync_run_id,
        items=items,
        cursor=next_cursor,
    )
    from app.media_ingest import ingest_source_media

    ingest_source_media(
        org_id=org_id,
        source_id=source_id,
        source_type=source["type"],
        items=items,
    )
    from app.alerts import evaluate_org_alerts
    from app.listening import refresh_org_query_matches
    from app.sentiment_store import rescore_mock_mentions, score_missing_mentions
    from app.tags import apply_org_tag_rules
    from app.theme_store import extract_org_themes

    score_missing_mentions(org_id=org_id)
    rescore_mock_mentions(org_id=org_id)
    refresh_org_query_matches(org_id=org_id)
    apply_org_tag_rules(org_id=org_id)
    extract_org_themes(org_id=org_id)
    evaluate_org_alerts(org_id=org_id)
    mark_sync_run_succeeded(conn, org_id=org_id, sync_run_id=sync_run_id)


def _persist_items_and_cursor(
    conn: psycopg.Connection,
    *,
    org_id: str,
    source_id: int,
    sync_run_id: int,
    items: list[dict[str, Any]],
    cursor: str | None,
) -> int:
    """Insert mentions and save the cursor in a single transaction."""
    scoped_org_id = require_org_id(org_id)
    inserted = 0
    try:
        with conn.cursor() as cur:
            for item in items:
                item_type = str(item.get("item_type") or "comment").strip().lower()
                if item_type not in {"post", "comment", "feedback", "blog"}:
                    item_type = "comment"
                media_links = item.get("media_links") or []
                if not isinstance(media_links, list):
                    media_links = []
                cur.execute(
                    """
                    insert into public.mentions (
                        org_id, source_id, external_id, author, author_url, body,
                        published_at, url, item_type, media_links
                    )
                    values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                    on conflict (org_id, source_id, external_id) do nothing
                    """,
                    (
                        scoped_org_id,
                        source_id,
                        item["external_id"],
                        item.get("author"),
                        item.get("author_url"),
                        item.get("body"),
                        item.get("published_at"),
                        item.get("url"),
                        item_type,
                        json.dumps([str(link) for link in media_links if link]),
                    ),
                )
                inserted += cur.rowcount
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
            cur.execute(
                """
                update public.sync_runs
                set fetched = %s,
                    inserted = %s
                where id = %s
                  and org_id = %s
                """,
                (len(items), inserted, sync_run_id, scoped_org_id),
            )
            if cur.rowcount != 1:
                raise RuntimeError("sync run not found for org_id")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return inserted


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
    change_id = None
    asset_id = None

    try:
        payload = _payload(job)
        if _is_webhook_job(payload):
            org_id = require_org_id(
                None if payload.get("org_id") is None else str(payload.get("org_id"))
            )
        elif _is_gbp_job(payload):
            org_id, sync_run_id = _require_gbp_job_ids(payload)
        elif _is_listing_publish_job(payload):
            org_id, change_id = _require_listing_publish_ids(payload)
        elif _is_media_analysis_job(payload):
            org_id, asset_id = _require_media_analysis_ids(payload)
        elif _is_tag_mentions_job(payload):
            org_id = _require_tag_mentions_org_id(payload)
        elif _is_extract_themes_job(payload):
            org_id = _require_extract_themes_org_id(payload)
        else:
            org_id, _, sync_run_id = _require_job_ids(payload)
        handler(conn, job)
    except Exception as exc:
        error = str(exc)
        logger.warning("job %s failed on attempt %s: %s", msg_id, read_ct, error)
        try:
            conn.rollback()
        except Exception:
            logger.exception("could not roll back failed job %s", msg_id)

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

        if org_id and change_id is not None and read_ct >= MAX_ATTEMPTS:
            try:
                mark_listing_change_failed(conn, org_id=org_id, change_id=change_id)
            except (OrgScopeError, RuntimeError):
                logger.exception("could not mark listing change failed for job %s", msg_id)

        if org_id and asset_id is not None and read_ct >= MAX_ATTEMPTS:
            try:
                mark_media_analysis_failed(
                    conn,
                    org_id=org_id,
                    asset_id=asset_id,
                    error=error,
                )
            except (OrgScopeError, RuntimeError):
                logger.exception("could not mark media asset failed for job %s", msg_id)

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


def enqueue_gbp_job(conn: psycopg.Connection, payload: dict[str, Any]) -> int:
    org_id, sync_run_id = _require_gbp_job_ids(payload)
    message = {
        "type": "gbp",
        "org_id": org_id,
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


def enqueue_listing_publish_job(conn: psycopg.Connection, payload: dict[str, Any]) -> int:
    org_id, change_id = _require_listing_publish_ids(payload)
    message = {
        "type": "listing_publish",
        "org_id": org_id,
        "change_id": change_id,
    }
    with conn.cursor() as cur:
        cur.execute(
            "select pgmq.send(%s, %s) as msg_id",
            (QUEUE_NAME, Jsonb(message)),
        )
        row = cur.fetchone()
    conn.commit()
    return int(row["msg_id"])


def enqueue_extract_themes_job(conn: psycopg.Connection, payload: dict[str, Any]) -> int:
    org_id = _require_extract_themes_org_id(payload)
    message = {
        "type": "extract_themes",
        "org_id": org_id,
    }
    with conn.cursor() as cur:
        cur.execute(
            "select pgmq.send(%s, %s) as msg_id",
            (QUEUE_NAME, Jsonb(message)),
        )
        row = cur.fetchone()
    conn.commit()
    return int(row["msg_id"])


def enqueue_tag_mentions_job(conn: psycopg.Connection, payload: dict[str, Any]) -> int:
    org_id = _require_tag_mentions_org_id(payload)
    message = {
        "type": "tag_mentions",
        "org_id": org_id,
    }
    with conn.cursor() as cur:
        cur.execute(
            "select pgmq.send(%s, %s) as msg_id",
            (QUEUE_NAME, Jsonb(message)),
        )
        row = cur.fetchone()
    conn.commit()
    return int(row["msg_id"])


def enqueue_media_analysis_job(conn: psycopg.Connection, payload: dict[str, Any]) -> int:
    org_id, asset_id = _require_media_analysis_ids(payload)
    message = {
        "type": "media_analysis",
        "org_id": org_id,
        "asset_id": asset_id,
    }
    with conn.cursor() as cur:
        cur.execute(
            "select pgmq.send(%s, %s) as msg_id",
            (QUEUE_NAME, Jsonb(message)),
        )
        row = cur.fetchone()
    conn.commit()
    return int(row["msg_id"])


def enqueue_webhook_job(conn: psycopg.Connection, payload: dict[str, Any]) -> int:
    org_id = require_org_id(
        None if payload.get("org_id") is None else str(payload.get("org_id"))
    )
    webhook_event_id = payload.get("webhook_event_id")
    event_id = payload.get("event_id")
    provider = payload.get("provider")
    if webhook_event_id is None or not event_id or not provider:
        raise ValueError("webhook_event_id, event_id and provider are required")

    message = {
        "type": "webhook",
        "org_id": org_id,
        "provider": str(provider),
        "event_id": str(event_id),
        "webhook_event_id": int(webhook_event_id),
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
