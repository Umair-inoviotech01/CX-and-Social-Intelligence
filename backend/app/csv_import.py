"""CSV mention import used while Reddit API access is unavailable."""

from __future__ import annotations

import csv
import io
from typing import Any

from fastapi import HTTPException

from app.db import get_connection
from app.org_scope import require_org_id

ALLOWED_TYPES = {"post", "comment", "feedback", "blog"}
REQUIRED_COLUMNS = {"external_id", "text"}


def import_mentions_csv(*, org_id: str, filename: str, raw: bytes) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    if not raw:
        raise HTTPException(status_code=400, detail="CSV file is empty")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=400, detail="CSV must be UTF-8") from exc

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise HTTPException(status_code=400, detail="CSV header row is required")
    headers = {name.strip().lower() for name in reader.fieldnames if name}
    missing = REQUIRED_COLUMNS - headers
    if missing:
        raise HTTPException(
            status_code=400,
            detail="CSV must include external_id and text columns",
        )

    query = (filename or "import.csv").strip() or "import.csv"
    inserted = 0
    fetched = 0
    items: list[dict[str, Any]] = []
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                insert into public.sources (org_id, type, query)
                values (%s, 'csv', %s)
                returning id
                """,
                (scoped_org_id, query),
            )
            source_id = int(cur.fetchone()["id"])
            for row in reader:
                normalized = {
                    (key or "").strip().lower(): (value or "").strip()
                    for key, value in row.items()
                }
                external_id = normalized.get("external_id") or ""
                body = normalized.get("text") or normalized.get("body") or ""
                if not external_id or not body:
                    continue
                fetched += 1
                item_type = (normalized.get("type") or "feedback").lower()
                if item_type not in ALLOWED_TYPES:
                    item_type = "feedback"
                media_links = [
                    part.strip()
                    for part in (normalized.get("media_links") or "").split(";")
                    if part.strip()
                ]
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
                        external_id,
                        normalized.get("author") or None,
                        normalized.get("author_url") or None,
                        body,
                        normalized.get("date") or None,
                        normalized.get("url") or None,
                        item_type,
                        _json_links(media_links),
                    ),
                )
                inserted += cur.rowcount
                items.append(
                    {
                        "external_id": external_id,
                        "media_links": media_links,
                    }
                )
        conn.commit()
    return {
        "org_id": scoped_org_id,
        "source_id": source_id,
        "fetched": fetched,
        "inserted": inserted,
        "items": items,
    }


def _json_links(links: list[str]) -> str:
    import json

    return json.dumps(links)
