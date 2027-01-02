"""Org-scoped tags, keyword rules, and mention assignments."""

from __future__ import annotations

import re
from typing import Any

from fastapi import HTTPException
from psycopg.errors import UniqueViolation

from app.db import get_connection
from app.org_scope import require_org_id

ALLOWED_TAG_TYPES = {"brand", "competitor", "product", "location", "theme", "cohort"}
ALLOWED_ASSIGN_SOURCES = {"rule", "ai", "manual"}
SAMPLE_TAGS = (
    {
        "name": "Sample brand",
        "type": "brand",
        "keywords": "sample brand, our brand",
    },
    {
        "name": "Sample competitor",
        "type": "competitor",
        "keywords": "sample competitor, rival brand",
    },
    {
        "name": "Sample product",
        "type": "product",
        "keywords": "sample product, sample sku",
    },
    {
        "name": "Sample location",
        "type": "location",
        "keywords": "sample location, sample store",
    },
    {
        "name": "Sample theme",
        "type": "theme",
        "keywords": "sample theme, sample topic",
    },
    {
        "name": "Sample cohort",
        "type": "cohort",
        "keywords": "sample cohort, sample segment",
    },
)


def _clean_name(value: str, field_name: str = "name") -> str:
    cleaned = (value or "").strip()
    if not cleaned:
        raise HTTPException(status_code=400, detail=f"{field_name} is required")
    return cleaned


def _clean_type(value: str) -> str:
    cleaned = (value or "").strip().lower()
    if cleaned not in ALLOWED_TAG_TYPES:
        raise HTTPException(
            status_code=400,
            detail="type must be brand, competitor, product, location, theme, or cohort",
        )
    return cleaned


def _clean_keywords(value: str) -> str:
    parts = [part.strip() for part in (value or "").split(",") if part.strip()]
    if not parts:
        raise HTTPException(status_code=400, detail="keywords are required")
    return ", ".join(parts)


def _clean_source(value: str) -> str:
    cleaned = (value or "").strip().lower()
    if cleaned not in ALLOWED_ASSIGN_SOURCES:
        raise HTTPException(status_code=400, detail="source must be rule, ai, or manual")
    return cleaned


def split_rule_keywords(keywords: str) -> list[str]:
    return [part.strip() for part in (keywords or "").split(",") if part.strip()]


def whole_word_match(text: str, keyword: str) -> bool:
    needle = (keyword or "").strip()
    if not needle:
        return False
    pattern = re.compile(r"(?<!\w)" + re.escape(needle) + r"(?!\w)", re.IGNORECASE)
    return pattern.search(text or "") is not None


def mention_matches_keywords(text: str, keywords: str) -> bool:
    return any(whole_word_match(text, keyword) for keyword in split_rule_keywords(keywords))


def _require_tag(cur: Any, *, org_id: str, tag_id: int) -> dict[str, Any]:
    cur.execute(
        """
        select id, org_id, name, type, created_at, updated_at
        from public.tags
        where id = %s
          and org_id = %s
        """,
        (tag_id, org_id),
    )
    row = cur.fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Tag not found")
    return dict(row)


def _require_mention(cur: Any, *, org_id: str, mention_id: int) -> None:
    cur.execute(
        """
        select id
        from public.mentions
        where id = %s
          and org_id = %s
        """,
        (mention_id, org_id),
    )
    if cur.fetchone() is None:
        raise HTTPException(status_code=404, detail="Mention not found")


def list_tags(*, org_id: str) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                select id, org_id, name, type, created_at, updated_at
                from public.tags
                where org_id = %s
                order by type, name, id
                """,
                (scoped_org_id,),
            )
            tags = [dict(row) for row in cur.fetchall()]
            cur.execute(
                """
                select id, org_id, tag_id, keywords, created_at, updated_at
                from public.tag_rules
                where org_id = %s
                order by id
                """,
                (scoped_org_id,),
            )
            rules = [dict(row) for row in cur.fetchall()]
    rules_by_tag: dict[int, list[dict[str, Any]]] = {}
    for rule in rules:
        rules_by_tag.setdefault(int(rule["tag_id"]), []).append(rule)
    for tag in tags:
        tag["rules"] = rules_by_tag.get(int(tag["id"]), [])
        tag["sample"] = str(tag["name"]).startswith("Sample ")
    return {
        "org_id": scoped_org_id,
        "tags": tags,
        "sample": any(tag["sample"] for tag in tags),
    }


def get_tag(*, org_id: str, tag_id: int) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            tag = _require_tag(cur, org_id=scoped_org_id, tag_id=tag_id)
            cur.execute(
                """
                select id, org_id, tag_id, keywords, created_at, updated_at
                from public.tag_rules
                where org_id = %s
                  and tag_id = %s
                order by id
                """,
                (scoped_org_id, tag_id),
            )
            tag["rules"] = [dict(row) for row in cur.fetchall()]
    tag["sample"] = str(tag["name"]).startswith("Sample ")
    return tag


def create_tag(*, org_id: str, name: str, tag_type: str) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    cleaned_name = _clean_name(name)
    cleaned_type = _clean_type(tag_type)
    with get_connection() as conn:
        with conn.cursor() as cur:
            try:
                cur.execute(
                    """
                    insert into public.tags (org_id, name, type)
                    values (%s, %s, %s)
                    returning id, org_id, name, type, created_at, updated_at
                    """,
                    (scoped_org_id, cleaned_name, cleaned_type),
                )
            except UniqueViolation as exc:
                conn.rollback()
                raise HTTPException(
                    status_code=409,
                    detail="A tag with that name already exists",
                ) from exc
            row = dict(cur.fetchone())
        conn.commit()
    row["rules"] = []
    row["sample"] = str(row["name"]).startswith("Sample ")
    return row


def update_tag(
    *,
    org_id: str,
    tag_id: int,
    name: str | None = None,
    tag_type: str | None = None,
) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            current = _require_tag(cur, org_id=scoped_org_id, tag_id=tag_id)
            next_name = _clean_name(name) if name is not None else current["name"]
            next_type = _clean_type(tag_type) if tag_type is not None else current["type"]
            try:
                cur.execute(
                    """
                    update public.tags
                    set name = %s,
                        type = %s,
                        updated_at = now()
                    where id = %s
                      and org_id = %s
                    returning id, org_id, name, type, created_at, updated_at
                    """,
                    (next_name, next_type, tag_id, scoped_org_id),
                )
            except UniqueViolation as exc:
                conn.rollback()
                raise HTTPException(
                    status_code=409,
                    detail="A tag with that name already exists",
                ) from exc
            row = dict(cur.fetchone())
        conn.commit()
    return get_tag(org_id=scoped_org_id, tag_id=int(row["id"]))


def delete_tag(*, org_id: str, tag_id: int) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            _require_tag(cur, org_id=scoped_org_id, tag_id=tag_id)
            cur.execute(
                """
                delete from public.tags
                where id = %s
                  and org_id = %s
                """,
                (tag_id, scoped_org_id),
            )
        conn.commit()
    return {"org_id": scoped_org_id, "id": tag_id, "deleted": True}


def list_tag_rules(*, org_id: str, tag_id: int | None = None) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    filters = ["org_id = %s"]
    params: list[Any] = [scoped_org_id]
    if tag_id is not None:
        filters.append("tag_id = %s")
        params.append(tag_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            if tag_id is not None:
                _require_tag(cur, org_id=scoped_org_id, tag_id=tag_id)
            cur.execute(
                f"""
                select id, org_id, tag_id, keywords, created_at, updated_at
                from public.tag_rules
                where {" and ".join(filters)}
                order by id
                """,
                params,
            )
            rows = [dict(row) for row in cur.fetchall()]
    return {"org_id": scoped_org_id, "rules": rows}


def create_tag_rule(*, org_id: str, tag_id: int, keywords: str) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    cleaned_keywords = _clean_keywords(keywords)
    with get_connection() as conn:
        with conn.cursor() as cur:
            _require_tag(cur, org_id=scoped_org_id, tag_id=tag_id)
            try:
                cur.execute(
                    """
                    insert into public.tag_rules (org_id, tag_id, keywords)
                    values (%s, %s, %s)
                    returning id, org_id, tag_id, keywords, created_at, updated_at
                    """,
                    (scoped_org_id, tag_id, cleaned_keywords),
                )
            except UniqueViolation as exc:
                conn.rollback()
                raise HTTPException(
                    status_code=409,
                    detail="That tag rule already exists",
                ) from exc
            row = dict(cur.fetchone())
        conn.commit()
    return row


def update_tag_rule(*, org_id: str, rule_id: int, keywords: str) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    cleaned_keywords = _clean_keywords(keywords)
    with get_connection() as conn:
        with conn.cursor() as cur:
            try:
                cur.execute(
                    """
                    update public.tag_rules
                    set keywords = %s,
                        updated_at = now()
                    where id = %s
                      and org_id = %s
                    returning id, org_id, tag_id, keywords, created_at, updated_at
                    """,
                    (cleaned_keywords, rule_id, scoped_org_id),
                )
            except UniqueViolation as exc:
                conn.rollback()
                raise HTTPException(
                    status_code=409,
                    detail="That tag rule already exists",
                ) from exc
            row = cur.fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="Tag rule not found")
        conn.commit()
    return dict(row)


def delete_tag_rule(*, org_id: str, rule_id: int) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                delete from public.tag_rules
                where id = %s
                  and org_id = %s
                returning id
                """,
                (rule_id, scoped_org_id),
            )
            row = cur.fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="Tag rule not found")
        conn.commit()
    return {"org_id": scoped_org_id, "id": rule_id, "deleted": True}


def list_mention_tags(
    *,
    org_id: str,
    mention_id: int | None = None,
    include_removed: bool = True,
) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    filters = ["mt.org_id = %s"]
    params: list[Any] = [scoped_org_id]
    if mention_id is not None:
        filters.append("mt.mention_id = %s")
        params.append(mention_id)
    if not include_removed:
        filters.append("mt.removed = false")
    with get_connection() as conn:
        with conn.cursor() as cur:
            if mention_id is not None:
                _require_mention(cur, org_id=scoped_org_id, mention_id=mention_id)
            cur.execute(
                f"""
                select mt.id, mt.org_id, mt.mention_id, mt.tag_id, mt.source, mt.removed,
                       mt.created_at, mt.updated_at, t.name as tag_name, t.type as tag_type
                from public.mention_tags mt
                join public.tags t
                  on t.id = mt.tag_id
                 and t.org_id = mt.org_id
                where {" and ".join(filters)}
                order by mt.id desc
                """,
                params,
            )
            rows = [dict(row) for row in cur.fetchall()]
    return {"org_id": scoped_org_id, "mention_tags": rows}


def assign_mention_tag(
    *,
    org_id: str,
    mention_id: int,
    tag_id: int,
    source: str = "manual",
) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    cleaned_source = _clean_source(source)
    with get_connection() as conn:
        with conn.cursor() as cur:
            _require_mention(cur, org_id=scoped_org_id, mention_id=mention_id)
            _require_tag(cur, org_id=scoped_org_id, tag_id=tag_id)
            if cleaned_source == "manual":
                cur.execute(
                    """
                    insert into public.mention_tags (org_id, mention_id, tag_id, source, removed)
                    values (%s, %s, %s, %s, false)
                    on conflict (org_id, mention_id, tag_id)
                    do update set
                      source = 'manual',
                      removed = false,
                      updated_at = now()
                    returning id, org_id, mention_id, tag_id, source, removed, created_at, updated_at
                    """,
                    (scoped_org_id, mention_id, tag_id, cleaned_source),
                )
            else:
                cur.execute(
                    """
                    insert into public.mention_tags (org_id, mention_id, tag_id, source, removed)
                    values (%s, %s, %s, %s, false)
                    on conflict (org_id, mention_id, tag_id)
                    do nothing
                    returning id, org_id, mention_id, tag_id, source, removed, created_at, updated_at
                    """,
                    (scoped_org_id, mention_id, tag_id, cleaned_source),
                )
            row = cur.fetchone()
            if row is None:
                cur.execute(
                    """
                    select id, org_id, mention_id, tag_id, source, removed, created_at, updated_at
                    from public.mention_tags
                    where org_id = %s
                      and mention_id = %s
                      and tag_id = %s
                    """,
                    (scoped_org_id, mention_id, tag_id),
                )
                row = cur.fetchone()
        conn.commit()
    return dict(row)


def update_mention_tag(
    *,
    org_id: str,
    mention_tag_id: int,
    removed: bool | None = None,
    source: str | None = None,
) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                select id, org_id, mention_id, tag_id, source, removed
                from public.mention_tags
                where id = %s
                  and org_id = %s
                """,
                (mention_tag_id, scoped_org_id),
            )
            current = cur.fetchone()
            if current is None:
                raise HTTPException(status_code=404, detail="Mention tag not found")
            next_removed = current["removed"] if removed is None else bool(removed)
            if source is not None:
                next_source = _clean_source(source)
            elif removed is not None:
                next_source = "manual"
            else:
                next_source = current["source"]
            cur.execute(
                """
                update public.mention_tags
                set removed = %s,
                    source = %s,
                    updated_at = now()
                where id = %s
                  and org_id = %s
                returning id, org_id, mention_id, tag_id, source, removed, created_at, updated_at
                """,
                (next_removed, next_source, mention_tag_id, scoped_org_id),
            )
            row = dict(cur.fetchone())
        conn.commit()
    return row


def delete_mention_tag(*, org_id: str, mention_tag_id: int) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                delete from public.mention_tags
                where id = %s
                  and org_id = %s
                returning id
                """,
                (mention_tag_id, scoped_org_id),
            )
            row = cur.fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="Mention tag not found")
        conn.commit()
    return {"org_id": scoped_org_id, "id": mention_tag_id, "deleted": True}


def apply_org_tag_rules(*, org_id: str) -> dict[str, Any]:
    """Tag old and new mentions from every source using whole-word rules."""
    scoped_org_id = require_org_id(org_id)
    assigned = 0
    skipped_removed = 0
    skipped_existing = 0
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                select tag_id, keywords
                from public.tag_rules
                where org_id = %s
                order by id
                """,
                (scoped_org_id,),
            )
            rules = [dict(row) for row in cur.fetchall()]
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
                select mention_id, tag_id, removed
                from public.mention_tags
                where org_id = %s
                """,
                (scoped_org_id,),
            )
            existing = {
                (int(row["mention_id"]), int(row["tag_id"])): bool(row["removed"])
                for row in cur.fetchall()
            }
            for mention in mentions:
                haystack = " ".join(
                    part
                    for part in (mention.get("body") or "", mention.get("extra_text") or "")
                    if part
                )
                matched_tags: set[int] = set()
                for rule in rules:
                    tag_id = int(rule["tag_id"])
                    if tag_id in matched_tags:
                        continue
                    if mention_matches_keywords(haystack, str(rule["keywords"])):
                        matched_tags.add(tag_id)
                mention_id = int(mention["id"])
                for tag_id in matched_tags:
                    key = (mention_id, tag_id)
                    if key in existing:
                        if existing[key]:
                            skipped_removed += 1
                        else:
                            skipped_existing += 1
                        continue
                    cur.execute(
                        """
                        insert into public.mention_tags (
                            org_id, mention_id, tag_id, source, removed
                        )
                        values (%s, %s, %s, 'rule', false)
                        on conflict (org_id, mention_id, tag_id) do nothing
                        returning id
                        """,
                        (scoped_org_id, mention_id, tag_id),
                    )
                    row = cur.fetchone()
                    if row is None:
                        skipped_existing += 1
                        existing[key] = False
                    else:
                        assigned += 1
                        existing[key] = False
        conn.commit()
    return {
        "org_id": scoped_org_id,
        "assigned": assigned,
        "skipped_existing": skipped_existing,
        "skipped_removed": skipped_removed,
    }


def enqueue_org_tag_rules(*, org_id: str) -> int:
    from worker import enqueue_tag_mentions_job

    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        return enqueue_tag_mentions_job(conn, {"org_id": scoped_org_id})


def seed_sample_tags(*, org_id: str) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    created = 0
    with get_connection() as conn:
        with conn.cursor() as cur:
            for sample in SAMPLE_TAGS:
                cur.execute(
                    """
                    insert into public.tags (org_id, name, type)
                    values (%s, %s, %s)
                    on conflict (org_id, name) do nothing
                    returning id
                    """,
                    (scoped_org_id, sample["name"], sample["type"]),
                )
                row = cur.fetchone()
                if row is None:
                    cur.execute(
                        """
                        select id
                        from public.tags
                        where org_id = %s
                          and name = %s
                        """,
                        (scoped_org_id, sample["name"]),
                    )
                    row = cur.fetchone()
                else:
                    created += 1
                tag_id = int(row["id"])
                cur.execute(
                    """
                    insert into public.tag_rules (org_id, tag_id, keywords)
                    values (%s, %s, %s)
                    on conflict (org_id, tag_id, keywords) do nothing
                    """,
                    (scoped_org_id, tag_id, sample["keywords"]),
                )
        conn.commit()
    payload = list_tags(org_id=scoped_org_id)
    payload["created"] = created
    payload["sample"] = True
    return payload
