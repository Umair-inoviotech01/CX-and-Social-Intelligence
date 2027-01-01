"""Private Supabase Storage access. The service key never leaves the backend."""

from __future__ import annotations

from typing import Any

import httpx
from fastapi import HTTPException

from app.config import get_settings

MEDIA_BUCKET = "media-assets"
SIGNED_URL_TTL_SECONDS = 60


class StorageError(RuntimeError):
    """Raised when Supabase Storage rejects a request."""


def _storage_headers(content_type: str | None = None) -> dict[str, str]:
    settings = get_settings()
    if not settings.supabase_url or not settings.supabase_secret_key:
        raise HTTPException(status_code=500, detail="Supabase storage is not configured")
    headers = {
        "Authorization": f"Bearer {settings.supabase_secret_key}",
        "apikey": settings.supabase_secret_key,
    }
    if content_type:
        headers["Content-Type"] = content_type
    return headers


def _storage_base() -> str:
    return get_settings().supabase_url.rstrip("/") + "/storage/v1"


def upload_media_object(*, path: str, data: bytes, content_type: str) -> None:
    url = f"{_storage_base()}/object/{MEDIA_BUCKET}/{path}"
    try:
        response = httpx.post(
            url,
            headers={**_storage_headers(content_type), "x-upsert": "false"},
            content=data,
            timeout=30.0,
        )
    except httpx.HTTPError as exc:
        raise StorageError("Could not upload media file") from exc
    if response.status_code >= 400:
        raise StorageError("Could not upload media file")


def download_media_object(*, path: str) -> bytes:
    url = f"{_storage_base()}/object/{MEDIA_BUCKET}/{path}"
    try:
        response = httpx.get(url, headers=_storage_headers(), timeout=60.0)
    except httpx.HTTPError as exc:
        raise StorageError("Could not download media file") from exc
    if response.status_code >= 400:
        raise StorageError("Could not download media file")
    return response.content


def delete_media_object(*, path: str) -> None:
    url = f"{_storage_base()}/object/{MEDIA_BUCKET}/{path}"
    try:
        httpx.delete(url, headers=_storage_headers(), timeout=15.0)
    except httpx.HTTPError:
        return


def create_signed_url(*, path: str, expires_in: int = SIGNED_URL_TTL_SECONDS) -> str:
    url = f"{_storage_base()}/object/sign/{MEDIA_BUCKET}/{path}"
    try:
        response = httpx.post(
            url,
            headers={**_storage_headers(), "Content-Type": "application/json"},
            json={"expiresIn": expires_in},
            timeout=15.0,
        )
    except httpx.HTTPError as exc:
        raise StorageError("Could not sign media URL") from exc
    if response.status_code >= 400:
        raise StorageError("Could not sign media URL")
    payload: dict[str, Any] = response.json() if response.content else {}
    signed = str(payload.get("signedURL") or payload.get("signedUrl") or "")
    if not signed:
        raise StorageError("Could not sign media URL")
    if signed.startswith("http://") or signed.startswith("https://"):
        return signed
    if not signed.startswith("/"):
        signed = "/" + signed
    return _storage_base() + signed
