from typing import Any

from fastapi import HTTPException
from psycopg.types.json import Jsonb

from datetime import date

from app.db import get_connection
from app.gbp.base import GbpClient
from app.gbp.client import get_gbp_client
from app.gbp.hierarchy import descendant_location_ids
from app.org_scope import require_org_id
from worker import enqueue_gbp_job

PAGE_SIZE = 20
LEVEL_ORDER = {"brand": 0, "region": 1, "store": 2}


def start_gbp_sync(*, org_id: str) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                insert into public.sync_runs (org_id, source_id, kind, status)
                values (%s, null, 'gbp', 'queued')
                returning id, org_id, source_id, kind, status, fetched, inserted, error,
                          started_at, finished_at
                """,
                (scoped_org_id,),
            )
            sync_run = dict(cur.fetchone())
        conn.commit()

        try:
            msg_id = enqueue_gbp_job(
                conn,
                {"type": "gbp", "org_id": scoped_org_id, "sync_run_id": sync_run["id"]},
            )
        except Exception as exc:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    update public.sync_runs
                    set status = 'failed',
                        error = %s,
                        finished_at = now()
                    where id = %s
                      and org_id = %s
                    """,
                    (str(exc), sync_run["id"], scoped_org_id),
                )
            conn.commit()
            raise HTTPException(status_code=500, detail="Could not enqueue GBP sync job") from exc

    sync_run["msg_id"] = msg_id
    return sync_run


def sync_gbp_data(conn: Any, *, org_id: str, client: GbpClient | None = None) -> tuple[int, int]:
    scoped_org_id = require_org_id(org_id)
    gbp = client or get_gbp_client(scoped_org_id)
    locations = gbp.list_locations()
    reviews = gbp.list_reviews()
    metrics = gbp.list_daily_metrics(days=30)
    fetched = len(locations) + len(reviews) + len(metrics)
    inserted = 0

    ordered_locations = sorted(
        locations,
        key=lambda item: LEVEL_ORDER.get(str(item.get("level")), 99),
    )
    location_ids: dict[str, int] = {}

    with conn.cursor() as cur:
        for location in ordered_locations:
            parent_id = None
            parent_google_name = location.get("parent_google_name")
            if parent_google_name:
                parent_id = location_ids.get(parent_google_name)
            cur.execute(
                """
                insert into public.locations (
                    org_id, google_name, parent_id, level, title, address, phone,
                    website, hours, category, description, lat, lng, verified
                )
                values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                on conflict (org_id, google_name)
                do update set
                    parent_id = excluded.parent_id,
                    level = excluded.level,
                    title = excluded.title,
                    address = excluded.address,
                    phone = excluded.phone,
                    website = excluded.website,
                    hours = excluded.hours,
                    category = excluded.category,
                    description = excluded.description,
                    lat = excluded.lat,
                    lng = excluded.lng,
                    verified = excluded.verified,
                    updated_at = now()
                returning id, google_name
                """,
                (
                    scoped_org_id,
                    location["google_name"],
                    parent_id,
                    location["level"],
                    location["title"],
                    location.get("address"),
                    location.get("phone"),
                    location.get("website"),
                    Jsonb(location.get("hours") or {}),
                    location.get("category"),
                    location.get("description"),
                    location.get("lat"),
                    location.get("lng"),
                    bool(location.get("verified")),
                ),
            )
            row = cur.fetchone()
            location_ids[str(row["google_name"])] = int(row["id"])
            inserted += 1

        for review in reviews:
            location_id = location_ids.get(review["location_google_name"])
            if location_id is None:
                raise RuntimeError("review location not found for org_id")
            cur.execute(
                """
                insert into public.reviews (
                    org_id, google_name, location_id, rating, comment, author,
                    created_at, status
                )
                values (%s, %s, %s, %s, %s, %s, %s, %s)
                on conflict (org_id, google_name)
                do update set
                    location_id = excluded.location_id,
                    rating = excluded.rating,
                    comment = excluded.comment,
                    author = excluded.author,
                    status = excluded.status
                """,
                (
                    scoped_org_id,
                    review["google_name"],
                    location_id,
                    review["rating"],
                    review.get("comment"),
                    review.get("author"),
                    review.get("created_at"),
                    review.get("status") or "new",
                ),
            )
            inserted += 1

        for metric in metrics:
            location_id = location_ids.get(metric["location_google_name"])
            if location_id is None:
                raise RuntimeError("metric location not found for org_id")
            cur.execute(
                """
                insert into public.daily_metrics (
                    org_id, location_id, date, metric, value
                )
                values (%s, %s, %s, %s, %s)
                on conflict (location_id, date, metric)
                do update set
                    value = excluded.value,
                    org_id = excluded.org_id
                """,
                (
                    scoped_org_id,
                    location_id,
                    metric["date"],
                    metric["metric"],
                    metric["value"],
                ),
            )
            inserted += 1

    return fetched, inserted


def list_locations(*, org_id: str) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                select id, org_id, google_name, parent_id, level, title, address,
                       phone, website, hours, category, description, lat, lng,
                       verified, created_at, updated_at
                from public.locations
                where org_id = %s
                order by id
                """,
                (scoped_org_id,),
            )
            rows = [dict(row) for row in cur.fetchall()]
    return {"org_id": scoped_org_id, "sample": True, "locations": rows}


def list_reviews(
    *,
    org_id: str,
    location_id: int | None = None,
    rating: int | None = None,
    status: str | None = None,
    page: int = 1,
) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    if page < 1:
        raise HTTPException(status_code=400, detail="page must be 1 or greater")
    if rating is not None and rating not in {1, 2, 3, 4, 5}:
        raise HTTPException(status_code=400, detail="rating must be between 1 and 5")

    filters = ["r.org_id = %s"]
    params: list[Any] = [scoped_org_id]
    if rating is not None:
        filters.append("r.rating = %s")
        params.append(rating)
    if status:
        filters.append("r.status = %s")
        params.append(status)

    offset = (page - 1) * PAGE_SIZE

    with get_connection() as conn:
        with conn.cursor() as cur:
            if location_id is not None:
                location_ids = descendant_location_ids(
                    cur,
                    org_id=scoped_org_id,
                    location_id=location_id,
                )
                filters.append("r.location_id = any(%s)")
                params.append(location_ids)
            where_sql = " and ".join(filters)
            cur.execute(
                f"""
                select count(*) as total
                from public.reviews r
                where {where_sql}
                """,
                params,
            )
            total = int(cur.fetchone()["total"])
            cur.execute(
                f"""
                select r.id, r.org_id, r.google_name, r.location_id, r.rating, r.comment,
                       r.author, r.created_at, r.status,
                       reply.id as reply_id, reply.text as reply_text,
                       reply.state as reply_state
                from public.reviews r
                left join lateral (
                    select id, text, state
                    from public.review_replies
                    where review_id = r.id
                      and org_id = r.org_id
                    order by created_at desc, id desc
                    limit 1
                ) reply on true
                where {where_sql}
                order by r.created_at desc, r.id desc
                limit %s offset %s
                """,
                [*params, PAGE_SIZE, offset],
            )
            rows = [dict(row) for row in cur.fetchall()]

    return {
        "org_id": scoped_org_id,
        "location_id": location_id,
        "rating": rating,
        "status": status,
        "page": page,
        "page_size": PAGE_SIZE,
        "total": total,
        "sample": True,
        "reviews": rows,
    }


def _parse_date(value: str | None, field_name: str) -> date | None:
    if value is None or not str(value).strip():
        return None
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"{field_name} must be an ISO date (YYYY-MM-DD)",
        ) from exc


def list_metrics(
    *,
    org_id: str,
    location_id: int | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    start = _parse_date(date_from, "from")
    end = _parse_date(date_to, "to")
    filters = ["org_id = %s"]
    params: list[Any] = [scoped_org_id]
    if location_id is not None:
        filters.append("location_id = %s")
        params.append(location_id)
    if start is not None:
        filters.append("date >= %s")
        params.append(start)
    if end is not None:
        filters.append("date <= %s")
        params.append(end)
    where_sql = " and ".join(filters)

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                select id, org_id, location_id, date, metric, value
                from public.daily_metrics
                where {where_sql}
                order by date desc, location_id, metric
                """,
                params,
            )
            rows = [dict(row) for row in cur.fetchall()]
    return {
        "org_id": scoped_org_id,
        "location_id": location_id,
        "from": start.isoformat() if start else None,
        "to": end.isoformat() if end else None,
        "metrics": rows,
    }


def get_gbp_sync_status(*, org_id: str) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                select id, org_id, kind, status, fetched, inserted, error,
                       started_at, finished_at
                from public.sync_runs
                where org_id = %s
                  and kind = 'gbp'
                order by started_at desc, id desc
                limit 1
                """,
                (scoped_org_id,),
            )
            row = cur.fetchone()
    return {"org_id": scoped_org_id, "last_run": dict(row) if row else None}


def create_review_reply(
    *,
    org_id: str,
    review_id: int,
    user_id: str,
    text: str,
) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    reply_text = (text or "").strip()
    if not reply_text:
        raise HTTPException(status_code=400, detail="text is required")

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                select id
                from public.reviews
                where id = %s
                  and org_id = %s
                """,
                (review_id, scoped_org_id),
            )
            review = cur.fetchone()
            if review is None:
                raise HTTPException(status_code=404, detail="Review not found")

            cur.execute(
                """
                insert into public.review_replies (org_id, review_id, text, state, user_id)
                values (%s, %s, %s, 'pending', %s)
                returning id, org_id, review_id, text, state, user_id, created_at, updated_at
                """,
                (scoped_org_id, review_id, reply_text, user_id),
            )
            reply = dict(cur.fetchone())
            cur.execute(
                """
                update public.reviews
                set status = 'replied'
                where id = %s
                  and org_id = %s
                """,
                (review_id, scoped_org_id),
            )
        conn.commit()
    return reply
