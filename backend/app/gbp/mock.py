import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from app.gbp.base import GbpDailyMetric, GbpLocation, GbpReview

METRIC_NAMES = ("impressions", "calls", "website_clicks")
METRIC_DAYS = 30

MOCK_LOCATIONS: list[GbpLocation] = [
    {
        "google_name": "accounts/100/locations/brand-northstar",
        "parent_google_name": None,
        "level": "brand",
        "title": "Northstar Coffee",
        "address": "1 Market Street, Seattle, WA",
        "phone": "+1-206-555-0100",
        "website": "https://northstar.example",
        "hours": {"mon_fri": "07:00-18:00", "sat_sun": "08:00-16:00"},
        "category": "Coffee shop",
        "description": "Neighborhood coffee brand.",
        "lat": 47.6097,
        "lng": -122.3331,
        "verified": True,
    },
    {
        "google_name": "accounts/100/locations/region-seattle",
        "parent_google_name": "accounts/100/locations/brand-northstar",
        "level": "region",
        "title": "Northstar Coffee Seattle",
        "address": "Seattle, WA",
        "phone": "+1-206-555-0101",
        "website": "https://northstar.example/seattle",
        "hours": {"mon_fri": "07:00-18:00", "sat_sun": "08:00-16:00"},
        "category": "Coffee shop",
        "description": "Seattle region listing.",
        "lat": 47.6062,
        "lng": -122.3321,
        "verified": True,
    },
    {
        "google_name": "accounts/100/locations/store-pike",
        "parent_google_name": "accounts/100/locations/region-seattle",
        "level": "store",
        "title": "Northstar Coffee Pike Place",
        "address": "1912 Pike Place, Seattle, WA",
        "phone": "+1-206-555-0199",
        "website": "https://northstar.example/pike",
        "hours": {"mon_sun": "06:30-19:00"},
        "category": "Coffee shop",
        "description": "Pike Place store.",
        "lat": 47.6094,
        "lng": -122.3415,
        "verified": True,
    },
]


def _build_reviews() -> list[GbpReview]:
    authors = [
        "alex",
        "blair",
        "casey",
        "drew",
        "eden",
        "finley",
        "gray",
        "harper",
        "indigo",
        "jules",
    ]
    comments = [
        "Great espresso and friendly staff.",
        "Busy at lunch but worth the wait.",
        "Oat milk latte was excellent.",
        "Seating is limited on weekends.",
        "Best cortado nearby.",
    ]
    location_names = [location["google_name"] for location in MOCK_LOCATIONS]
    reviews: list[GbpReview] = []
    start = date(2026, 11, 1)
    for index in range(20):
        reviews.append(
            {
                "google_name": f"accounts/100/locations/reviews/{index + 1}",
                "location_google_name": location_names[index % len(location_names)],
                "rating": (index % 5) + 1,
                "comment": comments[index % len(comments)],
                "author": authors[index % len(authors)],
                "created_at": f"{start + timedelta(days=index)}T15:00:00Z",
                "status": "new" if index % 4 else "replied",
            }
        )
    return reviews


def _build_metrics() -> list[GbpDailyMetric]:
    metrics: list[GbpDailyMetric] = []
    end = date(2026, 12, 29)
    for location_index, location in enumerate(MOCK_LOCATIONS):
        for day_offset in range(METRIC_DAYS):
            metric_date = end - timedelta(days=METRIC_DAYS - 1 - day_offset)
            for metric_index, metric in enumerate(METRIC_NAMES):
                metrics.append(
                    {
                        "location_google_name": location["google_name"],
                        "date": metric_date.isoformat(),
                        "metric": metric,
                        "value": float(10 + location_index * 3 + day_offset + metric_index),
                    }
                )
    return metrics


MOCK_REVIEWS = _build_reviews()
MOCK_METRICS = _build_metrics()
STATE_PATH = Path(__file__).resolve().parents[2] / ".mock_gbp_state.json"
EDITABLE_FIELDS = (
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


def _copy_locations(rows: list[GbpLocation]) -> list[GbpLocation]:
    copied: list[GbpLocation] = []
    for location in rows:
        item = dict(location)
        item["hours"] = dict(location.get("hours") or {})
        copied.append(item)  # type: ignore[arg-type]
    return copied


def _load_persisted_locations() -> list[GbpLocation]:
    if not STATE_PATH.is_file():
        return _copy_locations(MOCK_LOCATIONS)
    payload = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    if not isinstance(payload, list) or not payload:
        return _copy_locations(MOCK_LOCATIONS)
    return _copy_locations(payload)


def _save_persisted_locations(rows: list[GbpLocation]) -> None:
    STATE_PATH.write_text(json.dumps(rows, indent=2), encoding="utf-8")


class MockGbpClient:
    def __init__(self, persist: bool = False) -> None:
        self.persist = persist
        self._locations = (
            _load_persisted_locations() if persist else _copy_locations(MOCK_LOCATIONS)
        )

    def _current_locations(self) -> list[GbpLocation]:
        if self.persist:
            self._locations = _load_persisted_locations()
        return self._locations

    def list_locations(self) -> list[GbpLocation]:
        return _copy_locations(self._current_locations())

    def get_location(self, google_name: str) -> GbpLocation | None:
        for location in self._current_locations():
            if location["google_name"] == google_name:
                item = dict(location)
                item["hours"] = dict(location.get("hours") or {})
                return item  # type: ignore[return-value]
        return None

    def update_location(
        self,
        google_name: str,
        fields: dict[str, Any],
        validate_only: bool = False,
    ) -> GbpLocation:
        locations = self._current_locations()
        for location in locations:
            if location["google_name"] != google_name:
                continue
            for field, value in fields.items():
                if field not in EDITABLE_FIELDS:
                    raise ValueError(f"Unknown field: {field}")
                if validate_only:
                    continue
                if field == "hours":
                    location["hours"] = dict(value or {})
                else:
                    location[field] = value
            if self.persist and not validate_only:
                _save_persisted_locations(locations)
            updated = dict(location)
            updated["hours"] = dict(location.get("hours") or {})
            if validate_only:
                for field, value in fields.items():
                    if field == "hours":
                        updated["hours"] = dict(value or {})
                    else:
                        updated[field] = value
            return updated  # type: ignore[return-value]
        raise KeyError(f"Location not found: {google_name}")

    def list_reviews(self, location_google_name: str | None = None) -> list[GbpReview]:
        reviews = [dict(review) for review in MOCK_REVIEWS]
        if location_google_name:
            reviews = [
                review
                for review in reviews
                if review["location_google_name"] == location_google_name
            ]
        return reviews

    def list_daily_metrics(
        self,
        location_google_name: str | None = None,
        days: int = 30,
    ) -> list[GbpDailyMetric]:
        window = max(1, min(days, METRIC_DAYS))
        cutoff = date(2026, 12, 29) - timedelta(days=window - 1)
        metrics = [
            dict(metric)
            for metric in MOCK_METRICS
            if date.fromisoformat(metric["date"]) >= cutoff
        ]
        if location_google_name:
            metrics = [
                metric
                for metric in metrics
                if metric["location_google_name"] == location_google_name
            ]
        return metrics

