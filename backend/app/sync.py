from typing import Any

from fastapi import HTTPException

from app.connectors import CONNECTORS
from app.db import get_connection
from app.org_scope import require_org_id
from worker import enqueue_job

ALLOWED_SOURCE_TYPES = tuple(CONNECTORS)


def create_source(*, org_id: str, source_type: str, query: str) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    normalized_type = (source_type or "").strip().lower()
    if normalized_type not in ALLOWED_SOURCE_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"unsupported source type: {source_type}",
        )
    if query is None or not str(query).strip():
        raise HTTPException(status_code=400, detail="query is required")

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                insert into public.sources (org_id, type, query)
                values (%s, %s, %s)
                returning id, org_id, type, query, cursor, created_at, updated_at
                """,
                (scoped_org_id, normalized_type, str(query).strip()),
            )
            row = cur.fetchone()
        conn.commit()
    return dict(row)


def get_source(*, org_id: str, source_id: int) -> dict[str, Any] | None:
    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                select id, org_id, type, query, cursor, created_at, updated_at
                from public.sources
                where id = %s
                  and org_id = %s
                """,
                (source_id, scoped_org_id),
            )
            row = cur.fetchone()
    return dict(row) if row else None


def start_sync(*, org_id: str, source_id: int) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    source = get_source(org_id=scoped_org_id, source_id=source_id)
    if source is None:
        raise HTTPException(status_code=404, detail="Source not found")

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                insert into public.sync_runs (org_id, source_id, status)
                values (%s, %s, 'queued')
                returning id, org_id, source_id, status, fetched, inserted, error,
                          started_at, finished_at
                """,
                (scoped_org_id, source_id),
            )
            sync_run = dict(cur.fetchone())
        conn.commit()

        try:
            msg_id = enqueue_job(
                conn,
                {
                    "org_id": scoped_org_id,
                    "source_id": source_id,
                    "sync_run_id": sync_run["id"],
                },
            )
        except Exception as exc:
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
                    (str(exc), sync_run["id"], scoped_org_id),
                )
            conn.commit()
            raise HTTPException(status_code=500, detail="Could not enqueue sync job") from exc

    sync_run["msg_id"] = msg_id
    return sync_run


def sync_health(*, org_id: str) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                select id, type, query, cursor, updated_at
                from public.sources
                where org_id = %s
                order by id
                """,
                (scoped_org_id,),
            )
            sources = [dict(row) for row in cur.fetchall()]

            cur.execute(
                """
                select distinct on (source_id)
                    id, source_id, status, fetched, inserted, error,
                    started_at, finished_at
                from public.sync_runs
                where org_id = %s
                order by source_id, started_at desc, id desc
                """,
                (scoped_org_id,),
            )
            latest_runs = {
                int(row["source_id"]): dict(row)
                for row in cur.fetchall()
                if row["source_id"] is not None
            }

            cur.execute(
                """
                select status, count(*) as count
                from public.sync_runs
                where org_id = %s
                group by status
                """,
                (scoped_org_id,),
            )
            counts = {str(row["status"]): int(row["count"]) for row in cur.fetchall()}

    source_health = []
    degraded = False
    for source in sources:
        last_run = latest_runs.get(int(source["id"]))
        if last_run and last_run["status"] == "failed":
            degraded = True
        source_health.append({**source, "last_run": last_run})

    if counts.get("failed"):
        degraded = True

    return {
        "org_id": scoped_org_id,
        "status": "degraded" if degraded else "ok",
        "counts": {
            "queued": counts.get("queued", 0),
            "running": counts.get("running", 0),
            "succeeded": counts.get("succeeded", 0),
            "failed": counts.get("failed", 0),
        },
        "sources": source_health,
    }
