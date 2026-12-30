from __future__ import annotations

import csv
import io
from typing import Any

from app.db import get_connection
from app.gbp.hierarchy import fetch_org_locations
from app.gbp.sync import _parse_date
from app.org_scope import require_org_id

REPORT_COLUMNS = (
    "location_id",
    "title",
    "level",
    "parent_id",
    "rating",
    "review_count",
    "reply_rate",
    "impressions",
    "calls",
    "website_clicks",
    "average_rank",
)


def _children_map(locations: list[dict[str, Any]]) -> dict[int | None, list[int]]:
    children: dict[int | None, list[int]] = {}
    for location in locations:
        parent_id = location.get("parent_id")
        key = int(parent_id) if parent_id is not None else None
        children.setdefault(key, []).append(int(location["id"]))
    return children


def _subtree_ids(location_id: int, children: dict[int | None, list[int]]) -> list[int]:
    ids = [location_id]
    for child_id in children.get(location_id, []):
        ids.extend(_subtree_ids(child_id, children))
    return ids


def _avg(values: list[float]) -> float | None:
    if not values:
        return None
    return round(sum(values) / len(values), 2)


def build_location_reports(
    *,
    org_id: str,
    date_from: str | None = None,
    date_to: str | None = None,
) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    start = _parse_date(date_from, "from")
    end = _parse_date(date_to, "to")

    with get_connection() as conn:
        with conn.cursor() as cur:
            locations = fetch_org_locations(cur, scoped_org_id)
            cur.execute(
                """
                select r.location_id, r.rating, r.status,
                       exists (
                         select 1
                         from public.review_replies reply
                         where reply.review_id = r.id
                           and reply.org_id = r.org_id
                       ) as has_reply
                from public.reviews r
                where r.org_id = %s
                """,
                (scoped_org_id,),
            )
            reviews = [dict(row) for row in cur.fetchall()]

            metric_filters = ["org_id = %s"]
            metric_params: list[Any] = [scoped_org_id]
            if start is not None:
                metric_filters.append("date >= %s")
                metric_params.append(start)
            if end is not None:
                metric_filters.append("date <= %s")
                metric_params.append(end)
            cur.execute(
                f"""
                select location_id, metric, sum(value) as total
                from public.daily_metrics
                where {" and ".join(metric_filters)}
                group by location_id, metric
                """,
                metric_params,
            )
            metrics = [dict(row) for row in cur.fetchall()]

            cur.execute(
                """
                select k.location_id, r.rank, r.source
                from public.rank_results r
                join public.rank_keywords k
                  on k.id = r.keyword_id
                 and k.org_id = r.org_id
                where r.org_id = %s
                  and r.rank is not null
                """,
                (scoped_org_id,),
            )
            ranks = [dict(row) for row in cur.fetchall()]

    children = _children_map(locations)
    reports = []
    sample = True
    for location in locations:
        ids = set(_subtree_ids(int(location["id"]), children))
        node_reviews = [row for row in reviews if int(row["location_id"]) in ids]
        ratings = [float(row["rating"]) for row in node_reviews]
        replied = [
            row
            for row in node_reviews
            if row.get("status") == "replied" or row.get("has_reply")
        ]
        node_metrics = [row for row in metrics if int(row["location_id"]) in ids]
        metric_totals = {"impressions": 0.0, "calls": 0.0, "website_clicks": 0.0}
        for row in node_metrics:
            name = str(row["metric"])
            if name in metric_totals:
                metric_totals[name] += float(row["total"] or 0)
        node_ranks = [
            float(row["rank"])
            for row in ranks
            if int(row["location_id"]) in ids and row.get("rank") is not None
        ]
        if any(str(row.get("source") or "") == "csv" for row in ranks if int(row["location_id"]) in ids):
            sample = True
        reports.append(
            {
                "location_id": int(location["id"]),
                "title": location["title"],
                "level": location["level"],
                "parent_id": location.get("parent_id"),
                "rating": _avg(ratings),
                "review_count": len(node_reviews),
                "reply_rate": round(len(replied) / len(node_reviews), 2)
                if node_reviews
                else None,
                "impressions": metric_totals["impressions"],
                "calls": metric_totals["calls"],
                "website_clicks": metric_totals["website_clicks"],
                "average_rank": _avg(node_ranks),
            }
        )

    return {
        "org_id": scoped_org_id,
        "from": start.isoformat() if start else None,
        "to": end.isoformat() if end else None,
        "sample": sample,
        "reports": reports,
    }


def reports_csv(payload: dict[str, Any]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(REPORT_COLUMNS))
    writer.writeheader()
    for row in payload.get("reports") or []:
        writer.writerow({column: row.get(column) for column in REPORT_COLUMNS})
    return buffer.getvalue()
