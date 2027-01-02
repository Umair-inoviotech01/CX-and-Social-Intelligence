"""Org-scoped volume and sentiment trends."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from fastapi import HTTPException

from app.db import get_connection
from app.org_scope import require_org_id
from app.sentiment_store import score_missing_mentions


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


def build_trends(
    *,
    org_id: str,
    date_from: str | None = None,
    date_to: str | None = None,
    source_id: int | None = None,
    query_id: int | None = None,
    item_type: str | None = None,
) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    score_missing_mentions(org_id=scoped_org_id)
    start = _parse_date(date_from, "from")
    end = _parse_date(date_to, "to")

    filters = ["m.org_id = %s"]
    params: list[Any] = [scoped_org_id]
    if start is not None:
        filters.append("m.published_at >= %s")
        params.append(datetime.combine(start, datetime.min.time()))
    if end is not None:
        filters.append("m.published_at < (%s::date + interval '1 day')")
        params.append(end)
    if source_id is not None:
        filters.append("m.source_id = %s")
        params.append(source_id)
    mention_type = (item_type or "").strip().lower()
    if mention_type:
        if mention_type not in {"post", "comment", "feedback", "blog"}:
            raise HTTPException(status_code=400, detail="unsupported type filter")
        filters.append("m.item_type = %s")
        params.append(mention_type)
    if query_id is not None:
        filters.append(
            """
            exists (
              select 1
              from public.query_matches qm
              where qm.org_id = m.org_id
                and qm.query_id = %s
                and qm.mention_id = m.id
            )
            """
        )
        params.append(query_id)
    where_sql = " and ".join(filters)

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                select date(m.published_at) as day,
                       count(*) as volume,
                       count(*) filter (where m.sentiment_label = 'positive') as positive,
                       count(*) filter (where m.sentiment_label = 'neutral') as neutral,
                       count(*) filter (where m.sentiment_label = 'negative') as negative
                from public.mentions m
                where {where_sql}
                  and m.published_at is not null
                group by date(m.published_at)
                order by day
                """,
                params,
            )
            by_day = [dict(row) for row in cur.fetchall()]
            cur.execute(
                f"""
                select s.id as source_id, s.type as source_type, s.query as source_query,
                       count(*) as volume,
                       count(*) filter (where m.sentiment_label = 'positive') as positive,
                       count(*) filter (where m.sentiment_label = 'neutral') as neutral,
                       count(*) filter (where m.sentiment_label = 'negative') as negative
                from public.mentions m
                join public.sources s
                  on s.id = m.source_id
                 and s.org_id = m.org_id
                where {where_sql}
                group by s.id, s.type, s.query
                order by volume desc, s.id
                """,
                params,
            )
            by_source = [dict(row) for row in cur.fetchall()]
            cur.execute(
                """
                select q.id as query_id, q.name, q.query_text,
                       count(qm.id) as volume,
                       count(*) filter (where m.sentiment_label = 'positive') as positive,
                       count(*) filter (where m.sentiment_label = 'neutral') as neutral,
                       count(*) filter (where m.sentiment_label = 'negative') as negative
                from public.listening_queries q
                left join public.query_matches qm
                  on qm.query_id = q.id
                 and qm.org_id = q.org_id
                 and qm.mention_id is not null
                left join public.mentions m
                  on m.id = qm.mention_id
                 and m.org_id = q.org_id
                where q.org_id = %s
                group by q.id, q.name, q.query_text
                order by q.id
                """,
                (scoped_org_id,),
            )
            by_query = [dict(row) for row in cur.fetchall()]
            cur.execute(
                """
                select id, type, query
                from public.sources
                where org_id = %s
                order by id
                """,
                (scoped_org_id,),
            )
            sources = [dict(row) for row in cur.fetchall()]
            cur.execute(
                """
                select id, name
                from public.listening_queries
                where org_id = %s
                order by id
                """,
                (scoped_org_id,),
            )
            queries = [dict(row) for row in cur.fetchall()]

    return {
        "org_id": scoped_org_id,
        "from": start.isoformat() if start else None,
        "to": end.isoformat() if end else None,
        "source_id": source_id,
        "query_id": query_id,
        "by_day": by_day,
        "by_source": by_source,
        "by_query": by_query,
        "sources": sources,
        "queries": queries,
    }
