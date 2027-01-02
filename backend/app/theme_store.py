"""Persist org-scoped themes, merge similar names, and keep example mentions."""

from __future__ import annotations

import re
from typing import Any

from fastapi import HTTPException

from app.db import get_connection
from app.org_scope import require_org_id
from app.themes import get_theme_provider

EXAMPLE_LIMIT = 5
ALLOWED_STATUSES = {"pending", "approved"}
STEM_SUFFIXES = ("ing", "ings", "ed", "es", "s")
STEM_ALIASES = {
    "pric": "price",
    "pricing": "price",
    "servic": "service",
}


def normalize_theme_key(name: str) -> str:
    cleaned = re.sub(r"[^\w]+", " ", (name or "").casefold(), flags=re.UNICODE).strip()
    cleaned = cleaned.replace("_", " ")
    return re.sub(r"\s+", " ", cleaned).strip()


def _stem_token(token: str) -> str:
    word = token
    for suffix in STEM_SUFFIXES:
        if len(word) > len(suffix) + 2 and word.endswith(suffix):
            word = word[: -len(suffix)]
            break
    if word.endswith("ic"):
        word = f"{word}e"
    return STEM_ALIASES.get(token, STEM_ALIASES.get(word, word))


def theme_tokens(name: str) -> set[str]:
    return {_stem_token(part) for part in normalize_theme_key(name).split() if part}


def themes_are_similar(left: str, right: str) -> bool:
    left_key = normalize_theme_key(left)
    right_key = normalize_theme_key(right)
    if not left_key or not right_key:
        return False
    if left_key == right_key:
        return True
    left_tokens = theme_tokens(left_key)
    right_tokens = theme_tokens(right_key)
    if not left_tokens or not right_tokens:
        return False
    if left_tokens <= right_tokens or right_tokens <= left_tokens:
        return True
    overlap = left_tokens & right_tokens
    union = left_tokens | right_tokens
    return (len(overlap) / len(union)) >= 0.5


def _clean_name(value: str) -> str:
    cleaned = (value or "").strip()
    if not cleaned:
        raise HTTPException(status_code=400, detail="name is required")
    return cleaned[:80]


def _require_theme(cur: Any, *, org_id: str, theme_id: int) -> dict[str, Any]:
    cur.execute(
        """
        select id, org_id, name, canonical_key, status, provider, renamed,
               merged_into_id, created_at, updated_at
        from public.themes
        where id = %s
          and org_id = %s
        """,
        (theme_id, org_id),
    )
    row = cur.fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Theme not found")
    return dict(row)


def _active_theme_id(cur: Any, *, org_id: str, theme_id: int) -> int:
    current_id = theme_id
    seen: set[int] = set()
    while current_id not in seen:
        seen.add(current_id)
        cur.execute(
            """
            select id, merged_into_id
            from public.themes
            where id = %s
              and org_id = %s
            """,
            (current_id, org_id),
        )
        row = cur.fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Theme not found")
        if row["merged_into_id"] is None:
            return int(row["id"])
        current_id = int(row["merged_into_id"])
    return current_id


def _example_mentions(cur: Any, *, org_id: str, theme_id: int) -> list[dict[str, Any]]:
    cur.execute(
        """
        select m.id, m.body, m.author, m.published_at, m.url, s.type as source
        from public.mention_themes mt
        join public.mentions m
          on m.id = mt.mention_id
         and m.org_id = mt.org_id
        join public.sources s
          on s.id = m.source_id
         and s.org_id = m.org_id
        where mt.org_id = %s
          and mt.theme_id = %s
        order by m.published_at desc nulls last, m.id desc
        limit %s
        """,
        (org_id, theme_id, EXAMPLE_LIMIT),
    )
    return [dict(row) for row in cur.fetchall()]


def list_themes(*, org_id: str) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                select t.id, t.org_id, t.name, t.canonical_key, t.status, t.provider,
                       t.renamed, t.created_at, t.updated_at,
                       count(mt.id) as mention_count
                from public.themes t
                left join public.mention_themes mt
                  on mt.theme_id = t.id
                 and mt.org_id = t.org_id
                where t.org_id = %s
                  and t.merged_into_id is null
                group by t.id
                order by t.status, t.name, t.id
                """,
                (scoped_org_id,),
            )
            themes = []
            for row in cur.fetchall():
                item = dict(row)
                item["example_mentions"] = _example_mentions(
                    cur,
                    org_id=scoped_org_id,
                    theme_id=int(item["id"]),
                )
                themes.append(item)
    return {"org_id": scoped_org_id, "themes": themes}


def _upsert_theme(
    cur: Any,
    *,
    org_id: str,
    name: str,
    provider: str,
) -> int:
    canonical_key = normalize_theme_key(name)
    if not canonical_key:
        raise HTTPException(status_code=400, detail="theme name is required")
    cur.execute(
        """
        select id, merged_into_id, renamed, name
        from public.themes
        where org_id = %s
          and canonical_key = %s
        order by merged_into_id nulls first, id
        limit 1
        """,
        (org_id, canonical_key),
    )
    existing = cur.fetchone()
    if existing is not None:
        return _active_theme_id(cur, org_id=org_id, theme_id=int(existing["id"]))
    display_name = _clean_name(name)
    cur.execute(
        """
        select id
        from public.themes
        where org_id = %s
          and name = %s
          and merged_into_id is null
        """,
        (org_id, display_name),
    )
    named = cur.fetchone()
    if named is not None:
        return int(named["id"])
    cur.execute(
        """
        insert into public.themes (org_id, name, canonical_key, status, provider, renamed)
        values (%s, %s, %s, 'pending', %s, false)
        on conflict do nothing
        returning id
        """,
        (org_id, display_name, canonical_key, provider),
    )
    row = cur.fetchone()
    if row is not None:
        return int(row["id"])
    cur.execute(
        """
        select id
        from public.themes
        where org_id = %s
          and merged_into_id is null
          and (canonical_key = %s or name = %s)
        order by id
        limit 1
        """,
        (org_id, canonical_key, display_name),
    )
    row = cur.fetchone()
    if row is None:
        raise HTTPException(status_code=409, detail="Theme already exists")
    return int(row["id"])


def _assign_mention_theme(
    cur: Any,
    *,
    org_id: str,
    mention_id: int,
    theme_id: int,
) -> None:
    cur.execute(
        """
        insert into public.mention_themes (org_id, mention_id, theme_id)
        values (%s, %s, %s)
        on conflict (org_id, mention_id, theme_id) do nothing
        """,
        (org_id, mention_id, theme_id),
    )


def _merge_theme_into(
    cur: Any,
    *,
    org_id: str,
    source_id: int,
    target_id: int,
) -> None:
    if source_id == target_id:
        return
    cur.execute(
        """
        insert into public.mention_themes (org_id, mention_id, theme_id)
        select org_id, mention_id, %s
        from public.mention_themes
        where org_id = %s
          and theme_id = %s
        on conflict (org_id, mention_id, theme_id) do nothing
        """,
        (target_id, org_id, source_id),
    )
    cur.execute(
        """
        delete from public.mention_themes
        where org_id = %s
          and theme_id = %s
        """,
        (org_id, source_id),
    )
    cur.execute(
        """
        update public.themes
        set merged_into_id = %s,
            updated_at = now()
        where id = %s
          and org_id = %s
          and merged_into_id is null
        """,
        (target_id, source_id, org_id),
    )


def merge_similar_themes(*, org_id: str) -> int:
    scoped_org_id = require_org_id(org_id)
    merged = 0
    with get_connection() as conn:
        with conn.cursor() as cur:
            merged = _merge_similar_themes(cur, org_id=scoped_org_id)
        conn.commit()
    return merged


def _merge_similar_themes(cur: Any, *, org_id: str) -> int:
    cur.execute(
        """
        select t.id, t.name, t.canonical_key, t.status, t.renamed,
               count(mt.id) as mention_count
        from public.themes t
        left join public.mention_themes mt
          on mt.theme_id = t.id
         and mt.org_id = t.org_id
        where t.org_id = %s
          and t.merged_into_id is null
        group by t.id
        order by t.id
        """,
        (org_id,),
    )
    themes = [dict(row) for row in cur.fetchall()]
    merged = 0
    absorbed: set[int] = set()
    for index, left in enumerate(themes):
        left_id = int(left["id"])
        if left_id in absorbed:
            continue
        for right in themes[index + 1 :]:
            right_id = int(right["id"])
            if right_id in absorbed:
                continue
            if not themes_are_similar(str(left["canonical_key"]), str(right["canonical_key"])):
                continue
            survivor, absorbed_theme = _choose_survivor(left, right)
            _merge_theme_into(
                cur,
                org_id=org_id,
                source_id=int(absorbed_theme["id"]),
                target_id=int(survivor["id"]),
            )
            absorbed.add(int(absorbed_theme["id"]))
            merged += 1
            if int(survivor["id"]) == right_id:
                left = survivor
                left_id = right_id
    return merged


def _choose_survivor(left: dict[str, Any], right: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    def rank(row: dict[str, Any]) -> tuple[int, int, int, int]:
        return (
            1 if row.get("renamed") else 0,
            1 if row.get("status") == "approved" else 0,
            int(row.get("mention_count") or 0),
            -int(row["id"]),
        )

    if rank(right) > rank(left):
        return right, left
    return left, right


def extract_org_themes(*, org_id: str) -> dict[str, Any]:
    """Extract themes from old and new mentions, then merge similar names."""
    scoped_org_id = require_org_id(org_id)
    provider = get_theme_provider(for_real_mention=True)
    assigned = 0
    created = 0
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                select m.id, m.body,
                       coalesce(string_agg(f.text, ' '), '') as extra_text
                from public.mentions m
                left join public.media_assets a
                  on a.mention_id = m.id
                 and a.org_id = m.org_id
                left join public.media_findings f
                  on f.asset_id = a.id
                 and f.org_id = a.org_id
                 and f.kind in ('ocr', 'transcript')
                where m.org_id = %s
                group by m.id, m.body
                order by m.id
                """,
                (scoped_org_id,),
            )
            mentions = [dict(row) for row in cur.fetchall()]
            cur.execute(
                """
                select id
                from public.themes
                where org_id = %s
                """,
                (scoped_org_id,),
            )
            known_ids = {int(row["id"]) for row in cur.fetchall()}
            for mention in mentions:
                haystack = " ".join(
                    part
                    for part in (
                        mention.get("body") or "",
                        mention.get("extra_text") or "",
                    )
                    if part
                )
                hits = provider.extract(haystack)
                mention_id = int(mention["id"])
                seen_theme_ids: set[int] = set()
                for hit in hits:
                    if not normalize_theme_key(str(hit.get("name") or "")):
                        continue
                    theme_id = _upsert_theme(
                        cur,
                        org_id=scoped_org_id,
                        name=str(hit["name"]),
                        provider=str(hit.get("provider") or provider.provider),
                    )
                    if theme_id not in known_ids:
                        created += 1
                        known_ids.add(theme_id)
                    if theme_id in seen_theme_ids:
                        continue
                    seen_theme_ids.add(theme_id)
                    _assign_mention_theme(
                        cur,
                        org_id=scoped_org_id,
                        mention_id=mention_id,
                        theme_id=theme_id,
                    )
                    assigned += 1
            merged = _merge_similar_themes(cur, org_id=scoped_org_id)
        conn.commit()
    return {
        "org_id": scoped_org_id,
        "provider": provider.provider,
        "created": created,
        "assigned": assigned,
        "merged": merged,
    }


def update_theme(
    *,
    org_id: str,
    theme_id: int,
    name: str | None = None,
    status: str | None = None,
) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            current = _require_theme(cur, org_id=scoped_org_id, theme_id=theme_id)
            if current["merged_into_id"] is not None:
                raise HTTPException(status_code=409, detail="Theme was merged")
            next_name = current["name"] if name is None else _clean_name(name)
            next_status = current["status"]
            if status is not None:
                cleaned_status = status.strip().lower()
                if cleaned_status not in ALLOWED_STATUSES:
                    raise HTTPException(
                        status_code=400,
                        detail="status must be pending or approved",
                    )
                next_status = cleaned_status
            next_renamed = bool(current["renamed"]) or (
                name is not None and next_name != current["name"]
            )
            if next_name != current["name"]:
                cur.execute(
                    """
                    select id
                    from public.themes
                    where org_id = %s
                      and name = %s
                      and merged_into_id is null
                      and id <> %s
                    """,
                    (scoped_org_id, next_name, theme_id),
                )
                if cur.fetchone() is not None:
                    raise HTTPException(status_code=409, detail="Theme name already exists")
            cur.execute(
                """
                update public.themes
                set name = %s,
                    status = %s,
                    renamed = %s,
                    updated_at = now()
                where id = %s
                  and org_id = %s
                  and merged_into_id is null
                returning id, org_id, name, canonical_key, status, provider, renamed,
                          merged_into_id, created_at, updated_at
                """,
                (next_name, next_status, next_renamed, theme_id, scoped_org_id),
            )
            row = cur.fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="Theme not found")
            payload = dict(row)
            payload["example_mentions"] = _example_mentions(
                cur,
                org_id=scoped_org_id,
                theme_id=theme_id,
            )
        conn.commit()
    return payload


def enqueue_org_theme_extract(*, org_id: str) -> int:
    from worker import enqueue_extract_themes_job

    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        return enqueue_extract_themes_job(conn, {"org_id": scoped_org_id})
