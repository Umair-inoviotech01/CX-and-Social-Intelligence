"""Org-scoped reference logos used by OpenCV matching."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import HTTPException, UploadFile

from app.db import get_connection
from app.media import ALLOWED_TYPES, SIZE_LIMITS, read_upload
from app.org_scope import require_org_id
from app.storage import (
    SIGNED_URL_TTL_SECONDS,
    StorageError,
    create_signed_url,
    delete_media_object,
    download_media_object,
    upload_media_object,
)

LOGO_COLUMNS = "id, org_id, name, storage_path, content_type, created_at"


def _signed_logo(row: dict[str, Any]) -> dict[str, Any]:
    logo = dict(row)
    try:
        logo["signed_url"] = create_signed_url(path=str(logo["storage_path"]))
        logo["signed_url_expires_in"] = SIGNED_URL_TTL_SECONDS
    except StorageError:
        logo["signed_url"] = None
        logo["signed_url_expires_in"] = SIGNED_URL_TTL_SECONDS
    return logo


async def read_logo_upload(file: UploadFile) -> tuple[bytes, str, str]:
    return await read_upload(file, "image")


def create_media_logo(
    *,
    org_id: str,
    name: str,
    data: bytes,
    content_type: str,
    extension: str,
) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    label = (name or "").strip()
    if not label:
        raise HTTPException(status_code=400, detail="Logo name is required")
    if content_type not in ALLOWED_TYPES["image"]:
        raise HTTPException(status_code=400, detail="Unsupported image content type")
    if len(data) > SIZE_LIMITS["image"]:
        raise HTTPException(status_code=400, detail="image files must be 10 MB or smaller")

    storage_path = f"{scoped_org_id}/logos/{uuid.uuid4().hex}{extension}"
    try:
        upload_media_object(path=storage_path, data=data, content_type=content_type)
    except StorageError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    insert into public.media_logos (
                        org_id, name, storage_path, content_type
                    )
                    values (%s, %s, %s, %s)
                    returning {LOGO_COLUMNS}
                    """,
                    (scoped_org_id, label, storage_path, content_type),
                )
                logo = dict(cur.fetchone())
            conn.commit()
    except Exception:
        delete_media_object(path=storage_path)
        raise
    return _signed_logo(logo)


def list_media_logos(*, org_id: str) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                select {LOGO_COLUMNS}
                from public.media_logos
                where org_id = %s
                order by id desc
                """,
                (scoped_org_id,),
            )
            rows = [dict(row) for row in cur.fetchall()]
    return {
        "org_id": scoped_org_id,
        "logos": [_signed_logo(row) for row in rows],
    }


def list_logo_matches(*, org_id: str, logo_id: int | None = None) -> dict[str, Any]:
    """Return collected media whose OpenCV logo findings match uploaded logos."""
    scoped_org_id = require_org_id(org_id)
    filters = ["f.org_id = %s", "f.kind = 'logo'"]
    params: list[Any] = [scoped_org_id]
    if logo_id is not None:
        filters.append("l.id = %s")
        params.append(logo_id)
    where_sql = " and ".join(filters)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                select f.id, f.asset_id, f.text as logo_name, f.confidence,
                       f.review_status, a.mention_id, a.type as media_type,
                       m.author, m.body, m.url, s.type as source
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
                left join public.media_logos l
                  on l.org_id = f.org_id
                 and l.name = f.text
                where {where_sql}
                order by f.id desc
                """,
                params,
            )
            rows = [dict(row) for row in cur.fetchall()]
    return {"org_id": scoped_org_id, "matches": rows, "total": len(rows)}


def load_logo_references(*, org_id: str) -> list[dict[str, Any]]:
    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                select id, name, storage_path
                from public.media_logos
                where org_id = %s
                order by id
                """,
                (scoped_org_id,),
            )
            rows = [dict(row) for row in cur.fetchall()]

    references: list[dict[str, Any]] = []
    for row in rows:
        try:
            image_bytes = download_media_object(path=str(row["storage_path"]))
        except StorageError:
            continue
        references.append(
            {
                "id": int(row["id"]),
                "name": str(row["name"]),
                "image_bytes": image_bytes,
            }
        )
    return references
