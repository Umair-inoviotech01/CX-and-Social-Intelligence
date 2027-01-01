"""Org-scoped listening queries and match materialisation."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException

from app.db import get_connection
from app.org_scope import require_org_id
from app.query_parser import QueryParseError, compile_listening_query

MATCH_SQL = """
with compiled as (
  select to_tsquery('english', %s) as query
)
select 'mention' as matched_in, m.id as mention_id, null::bigint as asset_id,
       m.author, m.body as text, m.published_at, s.type as source_type
from public.mentions m
join public.sources s
  on s.id = m.source_id
 and s.org_id = m.org_id
cross join compiled
where m.org_id = %s
  and m.search_vector @@ compiled.query

union all

select f.kind as matched_in,
       a.mention_id,
       a.id as asset_id,
       m.author,
       f.text,
       coalesce(m.published_at, a.created_at) as published_at,
       s.type as source_type
from public.media_findings f
join public.media_assets a
  on a.id = f.asset_id
 and a.org_id = f.org_id
left join public.mentions m
  on m.id = a.mention_id
 and m.org_id = a.org_id
left join public.sources s
  on s.id = m.source_id
 and s.org_id = m.org_id
cross join compiled
where f.org_id = %s
  and f.kind in ('ocr', 'transcript')
  and to_tsvector('english', coalesce(f.text, '')) @@ compiled.query
"""


def _compile_or_400(query_text: str) -> str:
    try:
        return compile_listening_query(query_text)
    except QueryParseError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def preview_listening_query(*, org_id: str, query_text: str) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    compiled = _compile_or_400(query_text)
    matches = find_matches(org_id=scoped_org_id, tsquery=compiled)
    return {
        "org_id": scoped_org_id,
        "query_text": query_text.strip(),
        "tsquery": compiled,
        "matches": matches,
        "total": len(matches),
    }


def find_matches(*, org_id: str, tsquery: str) -> list[dict[str, Any]]:
    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(MATCH_SQL, (tsquery, scoped_org_id, scoped_org_id))
            rows = [dict(row) for row in cur.fetchall()]
    return rows


def list_listening_queries(*, org_id: str) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                select id, org_id, name, query_text, tsquery, created_at, updated_at
                from public.listening_queries
                where org_id = %s
                order by id desc
                """,
                (scoped_org_id,),
            )
            rows = [dict(row) for row in cur.fetchall()]
    return {"org_id": scoped_org_id, "queries": rows}


def save_listening_query(*, org_id: str, name: str, query_text: str) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    cleaned_name = (name or "").strip()
    cleaned_query = (query_text or "").strip()
    if not cleaned_name:
        raise HTTPException(status_code=400, detail="name is required")
    compiled = _compile_or_400(cleaned_query)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                insert into public.listening_queries (org_id, name, query_text, tsquery)
                values (%s, %s, %s, %s)
                on conflict (org_id, name) do update
                  set query_text = excluded.query_text,
                      tsquery = excluded.tsquery,
                      updated_at = now()
                returning id, org_id, name, query_text, tsquery, created_at, updated_at
                """,
                (scoped_org_id, cleaned_name, cleaned_query, compiled),
            )
            row = dict(cur.fetchone())
        conn.commit()
    matches = refresh_query_matches(org_id=scoped_org_id, query_id=int(row["id"]))
    row["match_count"] = matches
    return row


def refresh_query_matches(*, org_id: str, query_id: int) -> int:
    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                select id, tsquery
                from public.listening_queries
                where id = %s
                  and org_id = %s
                """,
                (query_id, scoped_org_id),
            )
            query = cur.fetchone()
            if query is None:
                raise HTTPException(status_code=404, detail="Listening query not found")
            cur.execute(
                """
                delete from public.query_matches
                where query_id = %s
                  and org_id = %s
                """,
                (query_id, scoped_org_id),
            )
        conn.commit()

    matches = find_matches(org_id=scoped_org_id, tsquery=str(query["tsquery"]))
    inserted = 0
    seen: set[tuple[Any, Any, Any]] = set()
    with get_connection() as conn:
        with conn.cursor() as cur:
            for match in matches:
                key = (match.get("mention_id"), match.get("asset_id"), match.get("matched_in"))
                if key in seen:
                    continue
                seen.add(key)
                cur.execute(
                    """
                    insert into public.query_matches (
                      org_id, query_id, mention_id, asset_id, matched_in
                    )
                    values (%s, %s, %s, %s, %s)
                    """,
                    (
                        scoped_org_id,
                        query_id,
                        match.get("mention_id"),
                        match.get("asset_id"),
                        match.get("matched_in"),
                    ),
                )
                inserted += 1
        conn.commit()
    return inserted


def refresh_org_query_matches(*, org_id: str) -> None:
    scoped_org_id = require_org_id(org_id)
    queries = list_listening_queries(org_id=scoped_org_id)["queries"]
    for query in queries:
        refresh_query_matches(org_id=scoped_org_id, query_id=int(query["id"]))


def list_query_matches(*, org_id: str, query_id: int) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                select id
                from public.listening_queries
                where id = %s
                  and org_id = %s
                """,
                (query_id, scoped_org_id),
            )
            if cur.fetchone() is None:
                raise HTTPException(status_code=404, detail="Listening query not found")
            cur.execute(
                """
                select id, org_id, query_id, mention_id, asset_id, matched_in, created_at
                from public.query_matches
                where query_id = %s
                  and org_id = %s
                order by id desc
                """,
                (query_id, scoped_org_id),
            )
            rows = [dict(row) for row in cur.fetchall()]
    return {"org_id": scoped_org_id, "query_id": query_id, "matches": rows}
