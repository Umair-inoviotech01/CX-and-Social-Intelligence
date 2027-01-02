"""Download mention media from allowed sources and queue analysis."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlparse

import httpx

from app.config import get_settings
from app.connectors.safety import UnsafeUrlError, assert_public_http_url, assert_redirect_chain
from app.db import get_connection
from app.media import ALLOWED_TYPES, SIZE_LIMITS, create_media_asset
from app.org_scope import require_org_id

ALLOWED_DOWNLOAD_SOURCES = {"hackernews", "stackexchange", "rss", "web", "csv"}
CONTENT_TYPE_ALIASES = {
    "image/jpg": "image/jpeg",
    "audio/mp3": "audio/mpeg",
}


def ingest_source_media(
    *,
    org_id: str,
    source_id: int,
    source_type: str,
    items: list[dict[str, Any]],
) -> int:
    scoped_org_id = require_org_id(org_id)
    if (source_type or "").strip().lower() not in ALLOWED_DOWNLOAD_SOURCES:
        return 0
    saved = 0
    for item in items:
        links = item.get("media_links") or []
        if not links:
            continue
        mention_id = _mention_id(
            org_id=scoped_org_id,
            source_id=source_id,
            external_id=str(item["external_id"]),
        )
        if mention_id is None:
            continue
        for link in links:
            if _save_link(
                org_id=scoped_org_id,
                mention_id=mention_id,
                source_type=source_type,
                url=str(link),
            ):
                saved += 1
    return saved


def _mention_id(*, org_id: str, source_id: int, external_id: str) -> int | None:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                select id
                from public.mentions
                where org_id = %s
                  and source_id = %s
                  and external_id = %s
                """,
                (org_id, source_id, external_id),
            )
            row = cur.fetchone()
    return int(row["id"]) if row else None


def _already_saved(*, org_id: str, mention_id: int, url: str) -> bool:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                select id
                from public.media_assets
                where org_id = %s
                  and mention_id = %s
                  and source_url = %s
                """,
                (org_id, mention_id, url),
            )
            return cur.fetchone() is not None


def _save_link(*, org_id: str, mention_id: int, source_type: str, url: str) -> bool:
    try:
        allowed_hosts = _allowed_hosts(source_type)
        assert_public_http_url(url, allowed_hosts=allowed_hosts)
    except UnsafeUrlError:
        return False
    if _already_saved(org_id=org_id, mention_id=mention_id, url=url):
        return False
    try:
        data, content_type, media_type, extension = _download(url, allowed_hosts)
    except Exception:
        return False
    asset = create_media_asset(
        org_id=org_id,
        media_type=media_type,
        data=data,
        content_type=content_type,
        extension=extension,
        mention_id=mention_id,
    )
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                update public.media_assets
                set source_url = %s,
                    updated_at = now()
                where id = %s
                  and org_id = %s
                """,
                (url, asset["id"], org_id),
            )
        conn.commit()
    return True


def _allowed_hosts(source_type: str) -> set[str] | None:
    if source_type == "web":
        return get_settings().allowed_scraper_domains()
    return None


def _download(
    url: str,
    allowed_hosts: set[str] | None,
) -> tuple[bytes, str, str, str]:
    timeout = get_settings().media_download_timeout_seconds
    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        response = client.get(url)
        chain = [str(item.url) for item in response.history] + [str(response.url)]
        assert_redirect_chain(chain, allowed_hosts=allowed_hosts)
        response.raise_for_status()
        content_type = (response.headers.get("content-type") or "").split(";")[0].strip().lower()
        content_type = CONTENT_TYPE_ALIASES.get(content_type, content_type)
        media_type, extension = _classify(content_type, str(response.url))
        data = response.content
        if not data:
            raise ValueError("empty media")
        if len(data) > SIZE_LIMITS[media_type]:
            raise ValueError("media exceeds size limit")
        return data, content_type or next(iter(ALLOWED_TYPES[media_type])), media_type, extension


def _classify(content_type: str, url: str) -> tuple[str, str]:
    for media_type, mapping in ALLOWED_TYPES.items():
        if content_type in mapping:
            return media_type, mapping[content_type]
    suffix = urlparse(url).path.lower()
    for media_type, mapping in ALLOWED_TYPES.items():
        for mime, extension in mapping.items():
            if suffix.endswith(extension) or (extension == ".jpg" and suffix.endswith(".jpeg")):
                return media_type, extension
    raise ValueError("unsupported media type")
