from datetime import date, datetime
from typing import Any

from fastapi import HTTPException

from app.db import get_connection
from app.org_scope import require_org_id
from app.sentiment_store import score_missing_mentions

PAGE_SIZE = 20
ALLOWED_ITEM_TYPES = {"post", "comment", "feedback", "blog"}
ALLOWED_SOURCES = {
    "youtube",
    "hackernews",
    "stackexchange",
    "rss",
    "web",
    "reddit",
    "csv",
}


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
    source: str | None = None,
    item_type: str | None = None,
    tag_id: int | None = None,
    page: int = 1,
) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    score_missing_mentions(org_id=scoped_org_id)
    query_text = (q or "").strip()
    start = _parse_date(date_from, "from")
    end = _parse_date(date_to, "to")
    source_type = (source or "").strip().lower()
    mention_type = (item_type or "").strip().lower()
    if page < 1:
        raise HTTPException(status_code=400, detail="page must be 1 or greater")
    if source_type and source_type not in ALLOWED_SOURCES:
        raise HTTPException(status_code=400, detail="unsupported source filter")
    if mention_type and mention_type not in ALLOWED_ITEM_TYPES:
        raise HTTPException(status_code=400, detail="unsupported type filter")

    filters = ["m.org_id = %s"]
    params: list[Any] = [scoped_org_id]

    if query_text:
        filters.append(
            """
            (
              m.search_vector @@ websearch_to_tsquery('english', %s)
              or exists (
                select 1
                from public.media_assets a
                join public.media_findings f
                  on f.asset_id = a.id
                 and f.org_id = a.org_id
                where a.org_id = m.org_id
                  and a.mention_id = m.id
                  and f.kind in ('ocr', 'transcript')
                  and to_tsvector('english', coalesce(f.text, ''))
                      @@ websearch_to_tsquery('english', %s)
              )
            )
            """
        )
        params.extend([query_text, query_text])
    if start is not None:
        filters.append("m.published_at >= %s")
        params.append(datetime.combine(start, datetime.min.time()))
    if end is not None:
        filters.append("m.published_at < (%s::date + interval '1 day')")
        params.append(end)
    if source_type:
        filters.append("s.type = %s")
        params.append(source_type)
    if mention_type:
        filters.append("m.item_type = %s")
        params.append(mention_type)
    if tag_id is not None:
        filters.append(
            """
            exists (
              select 1
              from public.mention_tags mt
              join public.tags t
                on t.id = mt.tag_id
               and t.org_id = mt.org_id
              where mt.org_id = m.org_id
                and mt.mention_id = m.id
                and mt.tag_id = %s
                and mt.removed = false
            )
            """
        )
        params.append(int(tag_id))

    where_sql = " and ".join(filters)
    offset = (page - 1) * PAGE_SIZE
    from_sql = """
        from public.mentions m
        join public.sources s
          on s.id = m.source_id
         and s.org_id = m.org_id
    """

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                select count(*) as total
                {from_sql}
                where {where_sql}
                """,
                params,
            )
            total = int(cur.fetchone()["total"])
            cur.execute(
                f"""
                select m.id, m.org_id, m.source_id, m.external_id, m.author, m.author_url,
                       m.body, m.published_at, m.url, m.item_type, m.media_links,
                       m.sentiment_label, m.sentiment_score, m.sentiment_topic,
                       m.sentiment_provider, m.sentiment_corrected,
                       s.type as source
                {from_sql}
                where {where_sql}
                order by m.published_at desc nulls last, m.id desc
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
        "source": source_type or None,
        "item_type": mention_type or None,
        "tag_id": int(tag_id) if tag_id is not None else None,
        "page": page,
        "page_size": PAGE_SIZE,
        "total": total,
        "mentions": rows,
    }
