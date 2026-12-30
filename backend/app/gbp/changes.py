from __future__ import annotations

from typing import Any

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from app.audit import audit
from app.db import get_connection
from app.gbp.client import get_gbp_client
from app.gbp.listings import LISTING_FIELDS, _values_match
from app.gbp.live import GbpApiError
from app.org_scope import require_org_id
from worker import enqueue_listing_publish_job

CHANGE_COLUMNS = (
    "id, org_id, location_id, old, new, mask, status, created_by, approved_by, "
    "created_at, updated_at"
)


def parse_mask(mask: str | None) -> list[str]:
    fields = []
    for part in str(mask or "").split(","):
        name = part.strip()
        if not name:
            continue
        if name not in LISTING_FIELDS:
            raise HTTPException(status_code=400, detail=f"Unknown field: {name}")
        if name not in fields:
            fields.append(name)
    if not fields:
        raise HTTPException(status_code=400, detail="Change mask is empty")
    return fields


def _serialize_change(row: dict[str, Any]) -> dict[str, Any]:
    change = dict(row)
    for key in ("created_by", "approved_by"):
        if change.get(key) is not None:
            change[key] = str(change[key])
    return change


def _fetch_change(cur: Any, *, org_id: str, change_id: int) -> dict[str, Any]:
    cur.execute(
        f"""
        select {CHANGE_COLUMNS}
        from public.listing_changes
        where id = %s
          and org_id = %s
        """,
        (change_id, org_id),
    )
    row = cur.fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Listing change not found")
    return dict(row)


def _fetch_location_google_name(cur: Any, *, org_id: str, location_id: int) -> str:
    cur.execute(
        """
        select google_name
        from public.locations
        where id = %s
          and org_id = %s
        """,
        (location_id, org_id),
    )
    row = cur.fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Location not found")
    return str(row["google_name"])


def _google_snapshot(google_name: str, org_id: str) -> dict[str, Any]:
    location = get_gbp_client(org_id).get_location(google_name)
    if location is None:
        raise HTTPException(status_code=404, detail="Google location not found")
    return dict(location)


def validate_change_against_google(change: dict[str, Any], google: dict[str, Any]) -> dict[str, Any]:
    fields = parse_mask(change.get("mask"))
    old_values = change.get("old") or {}
    conflicts = []
    preview_fields = []
    for field in fields:
        current = google.get(field)
        stored_old = old_values.get(field)
        matches_old = _values_match(current, stored_old)
        if not matches_old:
            conflicts.append(field)
        preview_fields.append(
            {
                "field": field,
                "old": stored_old,
                "new": (change.get("new") or {}).get(field),
                "google": current,
                "matches_old": matches_old,
            }
        )
    return {
        "valid": not conflicts,
        "conflicts": conflicts,
        "fields": preview_fields,
    }


def list_listing_changes(*, org_id: str, status: str | None = None) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    filters = ["c.org_id = %s"]
    params: list[Any] = [scoped_org_id]
    if status and str(status).strip():
        filters.append("c.status = %s")
        params.append(str(status).strip())
    where_sql = " and ".join(filters)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                select c.id, c.org_id, c.location_id, c.old, c.new, c.mask, c.status,
                       c.created_by, c.approved_by, c.created_at, c.updated_at,
                       l.title as location_title
                from public.listing_changes c
                join public.locations l
                  on l.id = c.location_id
                 and l.org_id = c.org_id
                where {where_sql}
                order by c.created_at desc, c.id desc
                """,
                params,
            )
            rows = [_serialize_change(dict(row)) for row in cur.fetchall()]
    return {"org_id": scoped_org_id, "status": status, "changes": rows}


def preview_listing_change(*, org_id: str, change_id: int) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            change = _fetch_change(cur, org_id=scoped_org_id, change_id=change_id)
            google_name = _fetch_location_google_name(
                cur,
                org_id=scoped_org_id,
                location_id=int(change["location_id"]),
            )
    google = _google_snapshot(google_name, scoped_org_id)
    validation = validate_change_against_google(change, google)
    if validation["valid"]:
        fields = parse_mask(change.get("mask"))
        patch = {field: (change.get("new") or {}).get(field) for field in fields}
        try:
            get_gbp_client(scoped_org_id).update_location(
                google_name,
                patch,
                validate_only=True,
            )
        except (GbpApiError, ValueError, KeyError) as exc:
            validation = {
                **validation,
                "valid": False,
                "google_error": str(exc),
            }
    return {
        "org_id": scoped_org_id,
        "change": _serialize_change(change),
        "google_name": google_name,
        "old": change.get("old") or {},
        "new": change.get("new") or {},
        "mask": change.get("mask"),
        "validation": validation,
    }


def submit_listing_change(*, org_id: str, change_id: int) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            change = _fetch_change(cur, org_id=scoped_org_id, change_id=change_id)
            if change["status"] != "draft":
                raise HTTPException(status_code=409, detail="Only draft changes can be submitted")
            cur.execute(
                f"""
                update public.listing_changes
                set status = 'pending',
                    updated_at = now()
                where id = %s
                  and org_id = %s
                  and status = 'draft'
                returning {CHANGE_COLUMNS}
                """,
                (change_id, scoped_org_id),
            )
            updated = cur.fetchone()
            if updated is None:
                raise HTTPException(status_code=409, detail="Only draft changes can be submitted")
        conn.commit()
    return _serialize_change(dict(updated))


def reject_listing_change(*, org_id: str, change_id: int, user_id: str) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            change = _fetch_change(cur, org_id=scoped_org_id, change_id=change_id)
            if change["status"] != "pending":
                raise HTTPException(status_code=409, detail="Only pending changes can be rejected")
            cur.execute(
                f"""
                update public.listing_changes
                set status = 'rejected',
                    approved_by = %s,
                    updated_at = now()
                where id = %s
                  and org_id = %s
                  and status = 'pending'
                returning {CHANGE_COLUMNS}
                """,
                (user_id, change_id, scoped_org_id),
            )
            updated = cur.fetchone()
            if updated is None:
                raise HTTPException(status_code=409, detail="Only pending changes can be rejected")
        conn.commit()
    return _serialize_change(dict(updated))


def approve_listing_change(*, org_id: str, change_id: int, user_id: str) -> dict[str, Any]:
    preview = preview_listing_change(org_id=org_id, change_id=change_id)
    change = preview["change"]
    if change["status"] != "pending":
        raise HTTPException(status_code=409, detail="Only pending changes can be approved")
    if not preview["validation"]["valid"]:
        raise HTTPException(
            status_code=409,
            detail="Google values changed since this draft was created",
        )

    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                update public.listing_changes
                set status = 'approved',
                    approved_by = %s,
                    updated_at = now()
                where id = %s
                  and org_id = %s
                  and status = 'pending'
                returning {CHANGE_COLUMNS}
                """,
                (user_id, change_id, scoped_org_id),
            )
            updated = cur.fetchone()
            if updated is None:
                raise HTTPException(status_code=409, detail="Only pending changes can be approved")
        conn.commit()
        try:
            msg_id = enqueue_listing_publish_job(
                conn,
                {
                    "type": "listing_publish",
                    "org_id": scoped_org_id,
                    "change_id": change_id,
                },
            )
        except Exception as exc:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    update public.listing_changes
                    set status = 'failed',
                        updated_at = now()
                    where id = %s
                      and org_id = %s
                    """,
                    (change_id, scoped_org_id),
                )
            conn.commit()
            raise HTTPException(status_code=500, detail="Could not enqueue publish job") from exc

    result = _serialize_change(dict(updated))
    result["msg_id"] = msg_id
    return result


def _mark_change_status(
    conn: Any,
    *,
    org_id: str,
    change_id: int,
    status: str,
    expected: str | None = None,
) -> None:
    scoped_org_id = require_org_id(org_id)
    sql = """
        update public.listing_changes
        set status = %s,
            updated_at = now()
        where id = %s
          and org_id = %s
    """
    params: list[Any] = [status, change_id, scoped_org_id]
    if expected:
        sql += " and status = %s"
        params.append(expected)
    with conn.cursor() as cur:
        cur.execute(sql, params)
        if cur.rowcount != 1:
            raise RuntimeError("listing change not found for org_id")
    conn.commit()


def publish_listing_change(conn: Any, *, org_id: str, change_id: int) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    with conn.cursor() as cur:
        change = _fetch_change(cur, org_id=scoped_org_id, change_id=change_id)
        google_name = _fetch_location_google_name(
            cur,
            org_id=scoped_org_id,
            location_id=int(change["location_id"]),
        )
    if change["status"] != "approved":
        raise RuntimeError("listing change is not approved")

    client = get_gbp_client(scoped_org_id)
    google = client.get_location(google_name)
    if google is None:
        _mark_change_status(
            conn,
            org_id=scoped_org_id,
            change_id=change_id,
            status="failed",
            expected="approved",
        )
        audit(
            scoped_org_id,
            str(change.get("approved_by") or change.get("created_by") or "system"),
            "listing.change_failed",
            {"type": "listing_change", "id": change_id, "reason": "google location missing"},
        )
        return {"id": change_id, "status": "failed"}

    validation = validate_change_against_google(change, dict(google))
    if not validation["valid"]:
        _mark_change_status(
            conn,
            org_id=scoped_org_id,
            change_id=change_id,
            status="failed",
            expected="approved",
        )
        audit(
            scoped_org_id,
            str(change.get("approved_by") or change.get("created_by") or "system"),
            "listing.change_failed",
            {
                "type": "listing_change",
                "id": change_id,
                "reason": "google values differ from stored old values",
                "conflicts": validation["conflicts"],
            },
        )
        return {"id": change_id, "status": "failed", "conflicts": validation["conflicts"]}

    fields = parse_mask(change.get("mask"))
    patch = {field: (change.get("new") or {}).get(field) for field in fields}
    client.update_location(google_name, patch)

    assignments = []
    params: list[Any] = []
    for field in fields:
        assignments.append(f"{field} = %s")
        value = patch[field]
        params.append(Jsonb(value or {}) if field == "hours" else value)
    params.extend([int(change["location_id"]), scoped_org_id])
    with conn.cursor() as cur:
        cur.execute(
            f"""
            update public.locations
            set {", ".join(assignments)},
                updated_at = now()
            where id = %s
              and org_id = %s
            """,
            params,
        )
        if cur.rowcount != 1:
            raise RuntimeError("location not found for org_id")
    conn.commit()
    _mark_change_status(
        conn,
        org_id=scoped_org_id,
        change_id=change_id,
        status="published",
        expected="approved",
    )
    audit(
        scoped_org_id,
        str(change.get("approved_by") or change.get("created_by") or "system"),
        "listing.change_publish",
        {"type": "listing_change", "id": change_id, "mask": change.get("mask")},
    )
    return {"id": change_id, "status": "published", "mask": change.get("mask")}
