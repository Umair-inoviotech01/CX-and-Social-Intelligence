import hashlib
import hmac
import json
from typing import Any

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from app.config import get_settings
from app.db import get_connection
from app.org_scope import OrgScopeError, require_org_id
from worker import enqueue_webhook_job

TEST_PROVIDER = "test"
SIGNATURE_HEADER = "X-Webhook-Signature"


def verify_signature(raw_body: bytes, signature: str | None) -> None:
    secret = get_settings().webhook_secret
    if not secret:
        raise HTTPException(status_code=500, detail="WEBHOOK_SECRET is not configured")
    if not signature:
        raise HTTPException(status_code=401, detail="Missing webhook signature")

    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    provided = signature.strip()
    if provided.lower().startswith("sha256="):
        provided = provided.split("=", 1)[1]
    if not hmac.compare_digest(expected, provided):
        raise HTTPException(status_code=401, detail="Invalid webhook signature")


def parse_event(raw_body: bytes) -> dict[str, Any]:
    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail="Webhook body must be JSON") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Webhook body must be a JSON object")

    event_id = payload.get("event_id")
    if event_id is None or not str(event_id).strip():
        raise HTTPException(status_code=400, detail="event_id is required")
    try:
        org_id = require_org_id(
            None if payload.get("org_id") is None else str(payload.get("org_id"))
        )
    except OrgScopeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "event_id": str(event_id).strip(),
        "org_id": org_id,
        "payload": payload,
    }


def store_and_queue_event(*, provider: str, event_id: str, org_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    normalized_provider = (provider or "").strip().lower()
    if normalized_provider != TEST_PROVIDER:
        raise HTTPException(
            status_code=501,
            detail="Only the generic test provider is implemented",
        )

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                insert into public.webhook_events (org_id, provider, event_id, payload)
                values (%s, %s, %s, %s)
                on conflict (provider, event_id) do nothing
                returning id, org_id, provider, event_id
                """,
                (scoped_org_id, normalized_provider, event_id, Jsonb(payload)),
            )
            row = cur.fetchone()
        if row is None:
            conn.commit()
            return {
                "status": "duplicate",
                "provider": normalized_provider,
                "event_id": event_id,
                "queued": False,
            }

        msg_id = enqueue_webhook_job(
            conn,
            {
                "type": "webhook",
                "org_id": scoped_org_id,
                "provider": normalized_provider,
                "event_id": event_id,
                "webhook_event_id": int(row["id"]),
            },
        )
    return {
        "status": "accepted",
        "provider": normalized_provider,
        "event_id": event_id,
        "queued": True,
        "webhook_event_id": int(row["id"]),
        "msg_id": msg_id,
    }
