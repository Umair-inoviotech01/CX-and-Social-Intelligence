from datetime import date, datetime
from typing import Any

from fastapi import HTTPException

from app.db import get_connection
from app.org_scope import require_org_id
from app.sentiment_store import score_missing_mentions

PAGE_SIZE = 20


def _parse_date(value: str | None, field_name: str) -> date | None:
    if value is None or not str(value).strip():
        return None
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"{field_name} must be an ISO date (YYYY-MM-DD)",
        ) from exc


def search_mentions(
    *,
    org_id: str,
    q: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    page: int = 1,
) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    score_missing_mentions(org_id=scoped_org_id)
    query_text = (q or "").strip()
    start = _parse_date(date_from, "from")
    end = _parse_date(date_to, "to")
    if page < 1:
        raise HTTPException(status_code=400, detail="page must be 1 or greater")

    filters = ["org_id = %s"]
    params: list[Any] = [scoped_org_id]

    if query_text:
        filters.append("search_vector @@ websearch_to_tsquery('english', %s)")
        params.append(query_text)
    if start is not None:
        filters.append("published_at >= %s")
        params.append(datetime.combine(start, datetime.min.time()))
    if end is not None:
        filters.append("published_at < (%s::date + interval '1 day')")
        params.append(end)

    where_sql = " and ".join(filters)
    offset = (page - 1) * PAGE_SIZE

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                select count(*) as total
                from public.mentions
                where {where_sql}
                """,
                params,
            )
            total = int(cur.fetchone()["total"])
            cur.execute(
                f"""
                select id, org_id, source_id, external_id, author, body,
                       published_at, url, sentiment_label, sentiment_score,
                       sentiment_topic, sentiment_provider, sentiment_corrected
                from public.mentions
                where {where_sql}
                order by published_at desc nulls last, id desc
                limit %s offset %s
                """,
                [*params, PAGE_SIZE, offset],
            )
            rows = [dict(row) for row in cur.fetchall()]

    return {
        "org_id": scoped_org_id,
        "q": query_text,
        "from": start.isoformat() if start else None,
        "to": end.isoformat() if end else None,
        "page": page,
        "page_size": PAGE_SIZE,
        "total": total,
        "mentions": rows,
    }
