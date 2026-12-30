from __future__ import annotations

import json
from typing import Any

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from app.db import get_connection
from app.org_scope import require_org_id

LISTING_FIELDS = (
    "title",
    "address",
    "phone",
    "website",
    "hours",
    "category",
    "description",
    "lat",
    "lng",
)
SHORT_DESCRIPTION_MIN = 40
MASTER_COLUMNS = (
    "id, org_id, location_id, title, address, phone, website, hours, "
    "category, description, lat, lng, created_at, updated_at"
)


def _is_empty(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str) and not value.strip():
        return True
    if isinstance(value, dict) and not value:
        return True
    if isinstance(value, list) and not value:
        return True
    return False


def _normalize(value: Any) -> Any:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        return json.dumps(value, sort_keys=True, default=str)
    if isinstance(value, float):
        return round(value, 6)
    return value


def _values_match(left: Any, right: Any) -> bool:
    if _is_empty(left) and _is_empty(right):
        return True
    return _normalize(left) == _normalize(right)


def listing_recommendations(master: dict[str, Any], google: dict[str, Any]) -> list[dict[str, str]]:
    recommendations: list[dict[str, str]] = []
    for field in LISTING_FIELDS:
        master_value = master.get(field)
        google_value = google.get(field)
        if _is_empty(master_value):
            recommendations.append(
                {
                    "field": field,
                    "code": "missing_field",
                    "message": f"Master listing is missing {field}.",
                }
            )
        elif not _values_match(master_value, google_value):
            recommendations.append(
                {
                    "field": field,
                    "code": "mismatch",
                    "message": f"Master {field} does not match Google.",
                }
            )

    description = master.get("description")
    if not _is_empty(description) and len(str(description).strip()) < SHORT_DESCRIPTION_MIN:
        recommendations.append(
            {
                "field": "description",
                "code": "short_description",
                "message": (
                    f"Master description is shorter than {SHORT_DESCRIPTION_MIN} characters."
                ),
            }
        )

    if _is_empty(master.get("hours")):
        recommendations.append(
            {
                "field": "hours",
                "code": "missing_hours",
                "message": "Master listing is missing hours.",
            }
        )
    return recommendations


def compare_listing_fields(master: dict[str, Any], google: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for field in LISTING_FIELDS:
        master_value = master.get(field)
        google_value = google.get(field)
        rows.append(
            {
                "field": field,
                "master": master_value,
                "google": google_value,
                "match": _values_match(master_value, google_value),
                "missing": _is_empty(master_value),
            }
        )
    return rows


def _google_fields(location: dict[str, Any]) -> dict[str, Any]:
    return {field: location.get(field) for field in LISTING_FIELDS}


def _master_fields(listing: dict[str, Any]) -> dict[str, Any]:
    return {field: listing.get(field) for field in LISTING_FIELDS}


def _fetch_location(cur: Any, *, org_id: str, location_id: int) -> dict[str, Any]:
    cur.execute(
        """
        select id, org_id, google_name, parent_id, level, title, address, phone,
               website, hours, category, description, lat, lng, verified
        from public.locations
        where id = %s
          and org_id = %s
        """,
        (location_id, org_id),
    )
    location = cur.fetchone()
    if location is None:
        raise HTTPException(status_code=404, detail="Location not found")
    return dict(location)


def _fetch_master(cur: Any, *, org_id: str, location_id: int) -> dict[str, Any] | None:
    cur.execute(
        f"""
        select {MASTER_COLUMNS}
        from public.master_listings
        where location_id = %s
          and org_id = %s
        """,
        (location_id, org_id),
    )
    row = cur.fetchone()
    return dict(row) if row else None


def _ensure_master(cur: Any, *, org_id: str, location: dict[str, Any]) -> dict[str, Any]:
    existing = _fetch_master(cur, org_id=org_id, location_id=int(location["id"]))
    if existing is not None:
        return existing
    cur.execute(
        f"""
        insert into public.master_listings (
            org_id, location_id, title, address, phone, website, hours,
            category, description, lat, lng
        )
        values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        on conflict (location_id) do nothing
        returning {MASTER_COLUMNS}
        """,
        (
            org_id,
            location["id"],
            location["title"],
            location.get("address"),
            location.get("phone"),
            location.get("website"),
            Jsonb(location.get("hours") or {}),
            location.get("category"),
            location.get("description"),
            location.get("lat"),
            location.get("lng"),
        ),
    )
    created = cur.fetchone()
    if created is not None:
        return dict(created)
    existing = _fetch_master(cur, org_id=org_id, location_id=int(location["id"]))
    if existing is None:
        raise HTTPException(status_code=500, detail="Could not create master listing")
    return existing


def list_master_listings(*, org_id: str) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    listings: list[dict[str, Any]] = []
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                select id, org_id, google_name, parent_id, level, title, address, phone,
                       website, hours, category, description, lat, lng, verified
                from public.locations
                where org_id = %s
                order by id
                """,
                (scoped_org_id,),
            )
            locations = [dict(row) for row in cur.fetchall()]
            for location in locations:
                master = _ensure_master(cur, org_id=scoped_org_id, location=location)
                google = _google_fields(location)
                master_values = _master_fields(master)
                recommendations = listing_recommendations(master_values, google)
                listings.append(
                    {
                        "location_id": location["id"],
                        "level": location["level"],
                        "title": location["title"],
                        "master_id": master["id"],
                        "mismatch_count": sum(
                            1 for item in recommendations if item["code"] == "mismatch"
                        ),
                        "recommendation_count": len(recommendations),
                    }
                )
        conn.commit()
    return {"org_id": scoped_org_id, "listings": listings}


def get_listing_comparison(*, org_id: str, location_id: int) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            location = _fetch_location(cur, org_id=scoped_org_id, location_id=location_id)
            master = _ensure_master(cur, org_id=scoped_org_id, location=location)
        conn.commit()
    google = _google_fields(location)
    master_values = _master_fields(master)
    return {
        "org_id": scoped_org_id,
        "location_id": location_id,
        "level": location["level"],
        "google_name": location["google_name"],
        "master": master,
        "google": google,
        "fields": compare_listing_fields(master_values, google),
        "recommendations": listing_recommendations(master_values, google),
    }


def update_master_listing(
    *,
    org_id: str,
    location_id: int,
    payload: dict[str, Any],
) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    title = str(payload.get("title") or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="title is required")

    hours = payload.get("hours")
    if hours is None:
        hours = {}
    if not isinstance(hours, dict):
        raise HTTPException(status_code=400, detail="hours must be an object")

    with get_connection() as conn:
        with conn.cursor() as cur:
            location = _fetch_location(cur, org_id=scoped_org_id, location_id=location_id)
            _ensure_master(cur, org_id=scoped_org_id, location=location)
            cur.execute(
                f"""
                update public.master_listings
                set title = %s,
                    address = %s,
                    phone = %s,
                    website = %s,
                    hours = %s,
                    category = %s,
                    description = %s,
                    lat = %s,
                    lng = %s,
                    updated_at = now()
                where location_id = %s
                  and org_id = %s
                returning {MASTER_COLUMNS}
                """,
                (
                    title,
                    payload.get("address"),
                    payload.get("phone"),
                    payload.get("website"),
                    Jsonb(hours),
                    payload.get("category"),
                    payload.get("description"),
                    payload.get("lat"),
                    payload.get("lng"),
                    location_id,
                    scoped_org_id,
                ),
            )
            updated = cur.fetchone()
            if updated is None:
                raise HTTPException(status_code=404, detail="Master listing not found")
        conn.commit()
    return dict(updated)


def create_listing_change_draft(
    *,
    org_id: str,
    location_id: int,
    user_id: str,
    fields: list[str],
) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    selected = []
    for field in fields:
        name = str(field).strip()
        if name not in LISTING_FIELDS:
            raise HTTPException(status_code=400, detail=f"Unknown field: {name}")
        if name not in selected:
            selected.append(name)
    if not selected:
        raise HTTPException(status_code=400, detail="Select at least one field")

    comparison = get_listing_comparison(org_id=scoped_org_id, location_id=location_id)
    old_values = {field: comparison["google"].get(field) for field in selected}
    new_values = {field: comparison["master"].get(field) for field in selected}

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                insert into public.listing_changes (
                    org_id, location_id, old, new, mask, status, created_by
                )
                values (%s, %s, %s, %s, %s, 'draft', %s)
                returning id, org_id, location_id, old, new, mask, status,
                          created_by, approved_by, created_at, updated_at
                """,
                (
                    scoped_org_id,
                    location_id,
                    Jsonb(old_values),
                    Jsonb(new_values),
                    ",".join(selected),
                    user_id,
                ),
            )
            change = dict(cur.fetchone())
        conn.commit()
    return change
