from __future__ import annotations

import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode

import httpx
from fastapi import HTTPException

from app.config import get_settings
from app.db import get_connection
from app.org_scope import require_org_id
from app.token_vault import read_token, save_token

GOOGLE_PROVIDER = "google"
GBP_SCOPE = "https://www.googleapis.com/auth/business.manage"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
STATE_TTL = timedelta(minutes=10)
REFRESH_SKEW_SECONDS = 60


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def create_authorization_url(*, org_id: str, user_id: str) -> dict[str, str]:
    scoped_org_id = require_org_id(org_id)
    settings = get_settings()
    if not settings.google_oauth_client_id or not settings.google_oauth_redirect_uri:
        raise HTTPException(status_code=500, detail="Google OAuth is not configured")

    state = secrets.token_urlsafe(32)
    expires_at = _utcnow() + STATE_TTL
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                insert into public.oauth_states (state, org_id, user_id, expires_at)
                values (%s, %s, %s, %s)
                """,
                (state, scoped_org_id, user_id, expires_at),
            )
        conn.commit()

    query = urlencode(
        {
            "client_id": settings.google_oauth_client_id,
            "redirect_uri": settings.google_oauth_redirect_uri,
            "response_type": "code",
            "scope": GBP_SCOPE,
            "access_type": "offline",
            "prompt": "consent",
            "include_granted_scopes": "true",
            "state": state,
        }
    )
    return {"authorization_url": f"{AUTH_URL}?{query}"}


def _consume_state(state: str) -> dict[str, Any]:
    if not state:
        raise HTTPException(status_code=400, detail="OAuth state is missing")
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                delete from public.oauth_states
                where state = %s
                returning org_id, user_id, expires_at
                """,
                (state,),
            )
            row = cur.fetchone()
        conn.commit()
    if row is None:
        raise HTTPException(status_code=400, detail="OAuth state check failed")
    expires_at = row["expires_at"]
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at < _utcnow():
        raise HTTPException(status_code=400, detail="OAuth state check failed")
    return {"org_id": str(row["org_id"]), "user_id": str(row["user_id"] or "")}


def _token_request(data: dict[str, str]) -> dict[str, Any]:
    settings = get_settings()
    if not settings.google_oauth_client_id or not settings.google_oauth_client_secret:
        raise HTTPException(status_code=500, detail="Google OAuth is not configured")
    payload = {
        "client_id": settings.google_oauth_client_id,
        "client_secret": settings.google_oauth_client_secret,
        **data,
    }
    try:
        response = httpx.post(TOKEN_URL, data=payload, timeout=20.0)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail="Google token request failed") from exc
    try:
        body = response.json() if response.content else {}
    except ValueError as exc:
        raise HTTPException(status_code=502, detail="Google token request failed") from exc
    if response.status_code >= 400:
        raise HTTPException(status_code=502, detail="Google token request failed")
    if not isinstance(body, dict) or not body.get("access_token"):
        raise HTTPException(status_code=502, detail="Google token request failed")
    return body


def _store_token_response(
    *,
    org_id: str,
    token_body: dict[str, Any],
    previous: dict[str, Any] | None = None,
) -> None:
    refresh_token = token_body.get("refresh_token") or (previous or {}).get("refresh_token")
    expires_in = int(token_body.get("expires_in") or 3600)
    record = {
        "access_token": token_body["access_token"],
        "refresh_token": refresh_token,
        "expires_at": (_utcnow() + timedelta(seconds=expires_in)).isoformat(),
        "token_type": token_body.get("token_type") or "Bearer",
        "scope": token_body.get("scope") or GBP_SCOPE,
    }
    save_token(org_id, GOOGLE_PROVIDER, json.dumps(record))


def exchange_authorization_code(*, code: str, state: str, denied: bool = False) -> str:
    claimed = _consume_state(state)
    if denied:
        return claimed["org_id"]
    if not code:
        raise HTTPException(status_code=400, detail="Authorization code is missing")
    settings = get_settings()
    token_body = _token_request(
        {
            "code": code,
            "grant_type": "authorization_code",
            "redirect_uri": settings.google_oauth_redirect_uri,
        }
    )
    _store_token_response(org_id=claimed["org_id"], token_body=token_body)
    return claimed["org_id"]


def _load_token_record(org_id: str) -> dict[str, Any]:
    raw = read_token(org_id, GOOGLE_PROVIDER)
    if not raw:
        raise HTTPException(status_code=409, detail="Google account is not connected")
    try:
        record = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=409, detail="Google account is not connected") from exc
    if not isinstance(record, dict) or not record.get("access_token"):
        raise HTTPException(status_code=409, detail="Google account is not connected")
    return record


def access_token_for_org(org_id: str) -> str:
    scoped_org_id = require_org_id(org_id)
    record = _load_token_record(scoped_org_id)
    expires_at_text = str(record.get("expires_at") or "")
    try:
        expires_at = datetime.fromisoformat(expires_at_text)
    except ValueError:
        expires_at = _utcnow()
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at - timedelta(seconds=REFRESH_SKEW_SECONDS) > _utcnow():
        return str(record["access_token"])

    refresh_token = record.get("refresh_token")
    if not refresh_token:
        raise HTTPException(status_code=409, detail="Google refresh token is missing")
    refreshed = _token_request(
        {
            "grant_type": "refresh_token",
            "refresh_token": str(refresh_token),
        }
    )
    _store_token_response(
        org_id=scoped_org_id,
        token_body=refreshed,
        previous=record,
    )
    return str(refreshed["access_token"])
