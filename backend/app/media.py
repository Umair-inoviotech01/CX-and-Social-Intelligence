"""Org-scoped media uploads, listing, and signed download URLs."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from fastapi import HTTPException, UploadFile

from app.db import get_connection
from app.org_scope import require_org_id
from app.storage import (
    SIGNED_URL_TTL_SECONDS,
    StorageError,
    create_signed_url,
    delete_media_object,
    upload_media_object,
)

ALLOWED_TYPES = {
    "image": {
        "image/jpeg": ".jpg",
        "image/png": ".png",
        "image/webp": ".webp",
        "image/gif": ".gif",
    },
    "video": {
        "video/mp4": ".mp4",
        "video/webm": ".webm",
        "video/quicktime": ".mov",
    },
    "audio": {
        "audio/mpeg": ".mp3",
        "audio/wav": ".wav",
        "audio/x-wav": ".wav",
        "audio/mp4": ".m4a",
        "audio/ogg": ".ogg",
        "audio/webm": ".webm",
    },
}

SIZE_LIMITS = {
    "image": 10 * 1024 * 1024,
    "video": 50 * 1024 * 1024,
    "audio": 20 * 1024 * 1024,
}

ASSET_COLUMNS = """
    id, org_id, mention_id, type, storage_path, status, error,
    content_type, byte_size, created_at, updated_at
"""


def _normalize_type(media_type: str) -> str:
    value = (media_type or "").strip().lower()
    if value not in ALLOWED_TYPES:
        raise HTTPException(status_code=400, detail="type must be image, video, or audio")
    return value


def _require_mention(*, org_id: str, mention_id: int | None) -> int | None:
    if mention_id is None:
        return None
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                select id
                from public.mentions
                where id = %s
                  and org_id = %s
                """,
                (mention_id, org_id),
            )
            row = cur.fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Mention not found")
    return int(row["id"])


def _signed_asset(row: dict[str, Any]) -> dict[str, Any]:
    asset = dict(row)
    try:
        asset["signed_url"] = create_signed_url(path=str(asset["storage_path"]))
        asset["signed_url_expires_in"] = SIGNED_URL_TTL_SECONDS
    except StorageError:
        asset["signed_url"] = None
        asset["signed_url_expires_in"] = SIGNED_URL_TTL_SECONDS
    return asset


async def read_upload(file: UploadFile, media_type: str) -> tuple[bytes, str, str]:
    normalized = _normalize_type(media_type)
    content_type = (file.content_type or "").split(";")[0].strip().lower()
    extension = ALLOWED_TYPES[normalized].get(content_type)
    if extension is None:
        suffix = Path(file.filename or "").suffix.lower()
        matched = next(
            (
                (mime, ext)
                for mime, ext in ALLOWED_TYPES[normalized].items()
                if ext == suffix or (suffix == ".jpeg" and ext == ".jpg")
            ),
            None,
        )
        if matched is None:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported {normalized} content type",
            )
        content_type, extension = matched

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="File is empty")
    if len(data) > SIZE_LIMITS[normalized]:
        raise HTTPException(
            status_code=400,
            detail=f"{normalized} files must be {SIZE_LIMITS[normalized] // (1024 * 1024)} MB or smaller",
        )
    return data, content_type, extension


def create_media_asset(
    *,
    org_id: str,
    media_type: str,
    data: bytes,
    content_type: str,
    extension: str,
    mention_id: int | None = None,
) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    normalized = _normalize_type(media_type)
    linked_mention_id = _require_mention(org_id=scoped_org_id, mention_id=mention_id)
    object_name = f"{uuid.uuid4().hex}{extension}"
    storage_path = f"{scoped_org_id}/{object_name}"

    try:
        upload_media_object(path=storage_path, data=data, content_type=content_type)
    except StorageError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    insert into public.media_assets (
                        org_id, mention_id, type, storage_path, status,
                        content_type, byte_size
                    )
                    values (%s, %s, %s, %s, 'queued', %s, %s)
                    returning {ASSET_COLUMNS}
                    """,
                    (
                        scoped_org_id,
                        linked_mention_id,
                        normalized,
                        storage_path,
                        content_type,
                        len(data),
                    ),
                )
                asset = dict(cur.fetchone())
            conn.commit()
    except Exception:
        delete_media_object(path=storage_path)
        raise

    from worker import enqueue_media_analysis_job

    try:
        with get_connection() as conn:
            msg_id = enqueue_media_analysis_job(
                conn,
                {"org_id": scoped_org_id, "asset_id": asset["id"]},
            )
    except Exception as exc:
        mark_media_asset_failed(
            org_id=scoped_org_id,
            asset_id=int(asset["id"]),
            error="Could not enqueue analysis job",
        )
        raise HTTPException(status_code=500, detail="Could not enqueue analysis job") from exc

    asset["msg_id"] = msg_id
    return _signed_asset(asset)


def list_media_assets(*, org_id: str) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                select {ASSET_COLUMNS}
                from public.media_assets
                where org_id = %s
                order by id desc
                """,
                (scoped_org_id,),
            )
            rows = [dict(row) for row in cur.fetchall()]
    return {
        "org_id": scoped_org_id,
        "assets": [_signed_asset(row) for row in rows],
    }


def get_media_asset(*, org_id: str, asset_id: int) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                select {ASSET_COLUMNS}
                from public.media_assets
                where id = %s
                  and org_id = %s
                """,
                (asset_id, scoped_org_id),
            )
            row = cur.fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="Media asset not found")
            cur.execute(
                """
                select id, org_id, asset_id, kind, text, confidence, box,
                       start_sec, end_sec, provider, review_status, created_at
                from public.media_findings
                where asset_id = %s
                  and org_id = %s
                order by start_sec nulls first, id
                """,
                (asset_id, scoped_org_id),
            )
            findings = [dict(item) for item in cur.fetchall()]
            cur.execute(
                """
                select id, org_id, asset_id, start_sec, storage_path, created_at
                from public.media_keyframes
                where asset_id = %s
                  and org_id = %s
                order by start_sec, id
                """,
                (asset_id, scoped_org_id),
            )
            keyframes = []
            for item in cur.fetchall():
                frame = dict(item)
                try:
                    frame["signed_url"] = create_signed_url(path=str(frame["storage_path"]))
                    frame["signed_url_expires_in"] = SIGNED_URL_TTL_SECONDS
                except StorageError:
                    frame["signed_url"] = None
                    frame["signed_url_expires_in"] = SIGNED_URL_TTL_SECONDS
                keyframes.append(frame)
    asset = _signed_asset(dict(row))
    asset["findings"] = findings
    asset["keyframes"] = keyframes
    return asset


def review_media_finding(
    *,
    org_id: str,
    asset_id: int,
    finding_id: int,
    review_status: str,
) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    status = (review_status or "").strip().lower()
    if status not in {"confirmed", "rejected"}:
        raise HTTPException(status_code=400, detail="review_status must be confirmed or rejected")

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                select id
                from public.media_assets
                where id = %s
                  and org_id = %s
                """,
                (asset_id, scoped_org_id),
            )
            if cur.fetchone() is None:
                raise HTTPException(status_code=404, detail="Media asset not found")
            cur.execute(
                """
                update public.media_findings
                set review_status = %s
                where id = %s
                  and asset_id = %s
                  and org_id = %s
                returning id, org_id, asset_id, kind, text, confidence, box,
                          start_sec, end_sec, provider, review_status, created_at
                """,
                (status, finding_id, asset_id, scoped_org_id),
            )
            finding = cur.fetchone()
            if finding is None:
                raise HTTPException(status_code=404, detail="Media finding not found")
        conn.commit()
    return dict(finding)


def mark_media_asset_failed(*, org_id: str, asset_id: int, error: str) -> None:
    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                update public.media_assets
                set status = 'failed',
                    error = %s,
                    updated_at = now()
                where id = %s
                  and org_id = %s
                """,
                (error, asset_id, scoped_org_id),
            )
        conn.commit()
