from __future__ import annotations

import csv
import io
from datetime import date, datetime, timezone
from typing import Any

from fastapi import HTTPException

from app.db import get_connection
from app.gbp.hierarchy import descendant_location_ids
from app.org_scope import require_org_id
from app.ranks import get_rank_provider

CSV_COLUMNS = ("keyword", "lat", "lng", "rank", "date")
GEO_OFFSETS = ((0.0, 0.0), (0.01, 0.0), (0.0, 0.01))


def _require_location(cur: Any, *, org_id: str, location_id: int) -> dict[str, Any]:
    cur.execute(
        """
        select id, org_id, title, lat, lng, level
        from public.locations
        where id = %s
          and org_id = %s
        """,
        (location_id, org_id),
    )
    row = cur.fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Location not found")
    return dict(row)


def _upsert_keyword(cur: Any, *, org_id: str, location_id: int, keyword: str) -> dict[str, Any]:
    cur.execute(
        """
        insert into public.rank_keywords (org_id, location_id, keyword)
        values (%s, %s, %s)
        on conflict (location_id, keyword)
        do update set keyword = excluded.keyword
        returning id, org_id, location_id, keyword, created_at
        """,
        (org_id, location_id, keyword),
    )
    return dict(cur.fetchone())


def list_rank_keywords(*, org_id: str, location_id: int | None = None) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    filters = ["k.org_id = %s"]
    params: list[Any] = [scoped_org_id]
    with get_connection() as conn:
        with conn.cursor() as cur:
            if location_id is not None:
                ids = descendant_location_ids(
                    cur, org_id=scoped_org_id, location_id=location_id
                )
                filters.append("k.location_id = any(%s)")
                params.append(ids)
            cur.execute(
                f"""
                select k.id, k.org_id, k.location_id, k.keyword, k.created_at,
                       l.title as location_title, l.level
                from public.rank_keywords k
                join public.locations l
                  on l.id = k.location_id
                 and l.org_id = k.org_id
                where {" and ".join(filters)}
                order by l.title, k.keyword
                """,
                params,
            )
            rows = [dict(row) for row in cur.fetchall()]
    return {"org_id": scoped_org_id, "location_id": location_id, "keywords": rows}


def create_rank_keyword(*, org_id: str, location_id: int, keyword: str) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    cleaned = (keyword or "").strip()
    if not cleaned:
        raise HTTPException(status_code=400, detail="keyword is required")
    with get_connection() as conn:
        with conn.cursor() as cur:
            _require_location(cur, org_id=scoped_org_id, location_id=location_id)
            row = _upsert_keyword(
                cur,
                org_id=scoped_org_id,
                location_id=location_id,
                keyword=cleaned,
            )
        conn.commit()
    return row


def list_rank_results(*, org_id: str, location_id: int | None = None) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    filters = ["r.org_id = %s"]
    params: list[Any] = [scoped_org_id]
    with get_connection() as conn:
        with conn.cursor() as cur:
            if location_id is not None:
                ids = descendant_location_ids(
                    cur, org_id=scoped_org_id, location_id=location_id
                )
                filters.append("k.location_id = any(%s)")
                params.append(ids)
            cur.execute(
                f"""
                select r.id, r.org_id, r.keyword_id, r.lat, r.lng, r.rank, r.checked_at,
                       r.source, k.keyword, k.location_id, l.title as location_title, l.level
                from public.rank_results r
                join public.rank_keywords k
                  on k.id = r.keyword_id
                 and k.org_id = r.org_id
                join public.locations l
                  on l.id = k.location_id
                 and l.org_id = r.org_id
                where {" and ".join(filters)}
                order by r.checked_at desc, r.id desc
                """,
                params,
            )
            rows = [dict(row) for row in cur.fetchall()]
    sample = any(str(row.get("source") or "") == "mock" for row in rows)
    return {
        "org_id": scoped_org_id,
        "location_id": location_id,
        "sample": sample,
        "results": rows,
    }


def _geo_points(location: dict[str, Any]) -> list[tuple[float, float]]:
    lat = location.get("lat")
    lng = location.get("lng")
    if lat is None or lng is None:
        raise HTTPException(status_code=400, detail="Location is missing coordinates")
    return [(float(lat) + dlat, float(lng) + dlng) for dlat, dlng in GEO_OFFSETS]


def check_location_ranks(*, org_id: str, location_id: int) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    provider = get_rank_provider()
    inserted = 0
    with get_connection() as conn:
        with conn.cursor() as cur:
            location = _require_location(cur, org_id=scoped_org_id, location_id=location_id)
            ids = descendant_location_ids(
                cur, org_id=scoped_org_id, location_id=location_id
            )
            cur.execute(
                """
                select id, title, lat, lng
                from public.locations
                where org_id = %s
                  and id = any(%s)
                order by id
                """,
                (scoped_org_id, ids),
            )
            locations = [dict(row) for row in cur.fetchall()]
            for node in locations:
                cur.execute(
                    """
                    select id, keyword
                    from public.rank_keywords
                    where org_id = %s
                      and location_id = %s
                    order by id
                    """,
                    (scoped_org_id, node["id"]),
                )
                keywords = [dict(row) for row in cur.fetchall()]
                if not keywords:
                    created = _upsert_keyword(
                        cur,
                        org_id=scoped_org_id,
                        location_id=int(node["id"]),
                        keyword="coffee near me",
                    )
                    keywords = [created]
                for keyword in keywords:
                    for lat, lng in _geo_points(node):
                        result = provider.check_rank(
                            keyword=str(keyword["keyword"]),
                            lat=lat,
                            lng=lng,
                            location_title=str(node["title"]),
                        )
                        cur.execute(
                            """
                            insert into public.rank_results (
                                org_id, keyword_id, lat, lng, rank, checked_at, source
                            )
                            values (%s, %s, %s, %s, %s, %s, %s)
                            """,
                            (
                                scoped_org_id,
                                keyword["id"],
                                result["lat"],
                                result["lng"],
                                result["rank"],
                                result["checked_at"],
                                result["source"],
                            ),
                        )
                        inserted += 1
        conn.commit()
    payload = list_rank_results(org_id=scoped_org_id, location_id=location_id)
    payload["inserted"] = inserted
    payload["source"] = provider.source
    payload["sample"] = provider.source == "mock"
    payload["location_title"] = location["title"]
    return payload


def _parse_csv_date(value: str) -> datetime:
    text = (value or "").strip()
    try:
        if "T" in text:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        else:
            parsed = datetime.combine(date.fromisoformat(text), datetime.min.time())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="date must be YYYY-MM-DD") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def import_rank_csv(*, org_id: str, location_id: int, csv_text: str) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    raw = (csv_text or "").strip()
    if not raw:
        raise HTTPException(status_code=400, detail="CSV content is required")

    reader = csv.DictReader(io.StringIO(raw))
    if reader.fieldnames is None:
        raise HTTPException(status_code=400, detail="CSV header is required")
    headers = [name.strip().lower() for name in reader.fieldnames]
    missing = [column for column in CSV_COLUMNS if column not in headers]
    if missing:
        raise HTTPException(
            status_code=400,
            detail="CSV must include keyword, lat, lng, rank, date",
        )

    inserted = 0
    with get_connection() as conn:
        with conn.cursor() as cur:
            _require_location(cur, org_id=scoped_org_id, location_id=location_id)
            for index, row in enumerate(reader, start=2):
                normalized = {
                    str(key).strip().lower(): (value or "").strip()
                    for key, value in row.items()
                    if key is not None
                }
                keyword = normalized.get("keyword") or ""
                if not keyword:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Row {index} is missing keyword",
                    )
                try:
                    lat = float(normalized["lat"])
                    lng = float(normalized["lng"])
                    rank = int(normalized["rank"])
                except (KeyError, TypeError, ValueError) as exc:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Row {index} has invalid lat, lng, or rank",
                    ) from exc
                checked_at = _parse_csv_date(normalized.get("date") or "")
                keyword_row = _upsert_keyword(
                    cur,
                    org_id=scoped_org_id,
                    location_id=location_id,
                    keyword=keyword,
                )
                cur.execute(
                    """
                    insert into public.rank_results (
                        org_id, keyword_id, lat, lng, rank, checked_at, source
                    )
                    values (%s, %s, %s, %s, %s, %s, 'csv')
                    """,
                    (
                        scoped_org_id,
                        keyword_row["id"],
                        lat,
                        lng,
                        rank,
                        checked_at,
                    ),
                )
                inserted += 1
        conn.commit()

    if inserted == 0:
        raise HTTPException(status_code=400, detail="CSV has no data rows")
    payload = list_rank_results(org_id=scoped_org_id, location_id=location_id)
    payload["inserted"] = inserted
    payload["source"] = "csv"
    return payload
