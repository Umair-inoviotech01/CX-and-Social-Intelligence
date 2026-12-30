from __future__ import annotations

from datetime import date, timedelta
from typing import Any
from urllib.parse import quote

import httpx

from app.gbp.base import GbpDailyMetric, GbpLocation, GbpReview
from app.gbp.oauth import access_token_for_org

ACCOUNT_MANAGEMENT_URL = "https://mybusinessaccountmanagement.googleapis.com/v1/accounts"
BUSINESS_INFORMATION_URL = "https://mybusinessbusinessinformation.googleapis.com/v1"
REVIEWS_URL = "https://businessprofilereviews.googleapis.com/v1alpha"
PERFORMANCE_URL = "https://businessprofileperformance.googleapis.com/v1"

LOCATION_READ_MASK = (
    "name,title,storefrontAddress,phoneNumbers,websiteUri,regularHours,"
    "categories,profile,latlng,metadata,relationshipData"
)
PERFORMANCE_METRICS = (
    "BUSINESS_IMPRESSIONS_DESKTOP_MAPS",
    "BUSINESS_IMPRESSIONS_DESKTOP_SEARCH",
    "BUSINESS_IMPRESSIONS_MOBILE_MAPS",
    "BUSINESS_IMPRESSIONS_MOBILE_SEARCH",
    "CALL_CLICKS",
    "WEBSITE_CLICKS",
)
METRIC_NAMES = {
    "BUSINESS_IMPRESSIONS_DESKTOP_MAPS": "impressions",
    "BUSINESS_IMPRESSIONS_DESKTOP_SEARCH": "impressions",
    "BUSINESS_IMPRESSIONS_MOBILE_MAPS": "impressions",
    "BUSINESS_IMPRESSIONS_MOBILE_SEARCH": "impressions",
    "CALL_CLICKS": "calls",
    "WEBSITE_CLICKS": "website_clicks",
}
FIELD_TO_GOOGLE = {
    "title": "title",
    "phone": "phoneNumbers",
    "website": "websiteUri",
    "address": "storefrontAddress",
    "hours": "regularHours",
    "category": "categories",
    "description": "profile",
    "lat": "latlng",
    "lng": "latlng",
}
STAR_RATINGS = {
    "ONE": 1,
    "TWO": 2,
    "THREE": 3,
    "FOUR": 4,
    "FIVE": 5,
    "STAR_RATING_UNSPECIFIED": 0,
}


class GbpApiError(RuntimeError):
    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


def location_resource_name(google_name: str) -> str:
    name = (google_name or "").strip()
    if "/locations/" in name:
        location_id = name.split("/locations/", 1)[1].split("/")[0]
        return f"locations/{location_id}"
    if name.startswith("locations/"):
        return "locations/" + name.split("/", 2)[1]
    return name


def _address_text(address: dict[str, Any] | None) -> str | None:
    if not address:
        return None
    parts = [str(line) for line in address.get("addressLines") or [] if line]
    for key in ("locality", "administrativeArea", "postalCode"):
        if address.get(key):
            parts.append(str(address[key]))
    return ", ".join(parts) or None


def _hours_text(hours: dict[str, Any] | None) -> dict[str, str]:
    periods = (hours or {}).get("periods") or []
    grouped: dict[str, list[str]] = {}
    for period in periods:
        day = str(period.get("openDay") or "").lower()
        if not day:
            continue
        open_time = _clock(period.get("openTime") or {})
        close_time = _clock(period.get("closeTime") or {})
        grouped.setdefault(day, []).append(f"{open_time}-{close_time}")
    return {day: ", ".join(values) for day, values in grouped.items()}


def _clock(value: dict[str, Any]) -> str:
    hours = int(value.get("hours") or 0)
    minutes = int(value.get("minutes") or 0)
    return f"{hours:02d}:{minutes:02d}"


DAY_GROUPS = {
    "mon_fri": ("MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY"),
    "sat_sun": ("SATURDAY", "SUNDAY"),
    "monday": ("MONDAY",),
    "tuesday": ("TUESDAY",),
    "wednesday": ("WEDNESDAY",),
    "thursday": ("THURSDAY",),
    "friday": ("FRIDAY",),
    "saturday": ("SATURDAY",),
    "sunday": ("SUNDAY",),
}


def map_location(payload: dict[str, Any]) -> GbpLocation:
    metadata = payload.get("metadata") or {}
    latlng = payload.get("latlng") or {}
    category = ((payload.get("categories") or {}).get("primaryCategory") or {}).get(
        "displayName"
    )
    profile = payload.get("profile") or {}
    phone = ((payload.get("phoneNumbers") or {}).get("primaryPhone"))
    return {
        "google_name": str(payload.get("name") or ""),
        "parent_google_name": None,
        "level": "store",
        "title": str(payload.get("title") or ""),
        "address": _address_text(payload.get("storefrontAddress")),
        "phone": str(phone) if phone else None,
        "website": payload.get("websiteUri"),
        "hours": _hours_text(payload.get("regularHours")),
        "category": str(category) if category else None,
        "description": profile.get("description"),
        "lat": latlng.get("latitude"),
        "lng": latlng.get("longitude"),
        "verified": bool(metadata.get("hasVoiceOfMerchant")),
    }


def _parse_clock(value: str) -> dict[str, int]:
    hours_text, _, minutes_text = value.partition(":")
    return {"hours": int(hours_text or 0), "minutes": int(minutes_text or 0)}


def regular_hours_from_app(hours: dict[str, Any]) -> dict[str, Any]:
    if "periods" in hours:
        return hours
    periods: list[dict[str, Any]] = []
    for key, value in hours.items():
        days = DAY_GROUPS.get(str(key).lower())
        if not days or not isinstance(value, str) or "-" not in value:
            continue
        open_text, close_text = value.split("-", 1)
        for day in days:
            periods.append(
                {
                    "openDay": day,
                    "openTime": _parse_clock(open_text.strip()),
                    "closeDay": day,
                    "closeTime": _parse_clock(close_text.strip()),
                }
            )
    return {"periods": periods}


def google_patch_body(fields: dict[str, Any]) -> tuple[dict[str, Any], str]:
    body: dict[str, Any] = {}
    mask: list[str] = []
    if "title" in fields:
        body["title"] = fields["title"]
        mask.append("title")
    if "phone" in fields:
        body["phoneNumbers"] = {"primaryPhone": fields["phone"]}
        mask.append("phoneNumbers")
    if "website" in fields:
        body["websiteUri"] = fields["website"]
        mask.append("websiteUri")
    if "description" in fields:
        body["profile"] = {"description": fields["description"]}
        mask.append("profile")
    if "category" in fields:
        category_value = str(fields["category"] or "")
        primary = (
            {"name": category_value}
            if category_value.startswith("categories/")
            else {"displayName": category_value}
        )
        body["categories"] = {"primaryCategory": primary}
        mask.append("categories")
    if "address" in fields and fields["address"]:
        body["storefrontAddress"] = {"addressLines": [fields["address"]]}
        mask.append("storefrontAddress")
    if "hours" in fields and isinstance(fields["hours"], dict):
        body["regularHours"] = regular_hours_from_app(fields["hours"])
        mask.append("regularHours")
    if "lat" in fields or "lng" in fields:
        body["latlng"] = {
            "latitude": fields.get("lat"),
            "longitude": fields.get("lng"),
        }
        mask.append("latlng")
    unknown = [name for name in fields if name not in FIELD_TO_GOOGLE]
    if unknown:
        raise ValueError(f"Unknown field: {unknown[0]}")
    if not mask:
        raise ValueError("updateMask is empty")
    return body, ",".join(dict.fromkeys(mask))


def _rating(value: Any) -> int:
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isdigit():
        return int(value)
    return STAR_RATINGS.get(str(value or "").upper(), 0)


def map_review(payload: dict[str, Any], location_name: str) -> GbpReview:
    reply = payload.get("reviewReply") or {}
    return {
        "google_name": str(payload.get("name") or payload.get("reviewId") or ""),
        "location_google_name": location_name,
        "rating": _rating(payload.get("starRating")),
        "comment": payload.get("comment"),
        "author": ((payload.get("reviewer") or {}).get("displayName")),
        "created_at": str(payload.get("createTime") or payload.get("updateTime") or ""),
        "status": "replied" if reply.get("comment") else "new",
    }


def map_metrics(location_name: str, payload: dict[str, Any]) -> list[GbpDailyMetric]:
    totals: dict[tuple[str, str], float] = {}
    for group in payload.get("multiDailyMetricTimeSeries") or []:
        for series in group.get("dailyMetricTimeSeries") or []:
            metric_name = METRIC_NAMES.get(str(series.get("dailyMetric") or ""))
            if not metric_name:
                continue
            dated_values = ((series.get("timeSeries") or {}).get("datedValues")) or []
            for point in dated_values:
                day = point.get("date") or {}
                if not day.get("year"):
                    continue
                metric_date = date(
                    int(day["year"]),
                    int(day.get("month") or 1),
                    int(day.get("day") or 1),
                ).isoformat()
                key = (metric_date, metric_name)
                totals[key] = totals.get(key, 0) + float(point.get("value") or 0)
    return [
        {
            "location_google_name": location_name,
            "date": metric_date,
            "metric": metric_name,
            "value": value,
        }
        for (metric_date, metric_name), value in sorted(totals.items())
    ]


class LiveGbpClient:
    def __init__(
        self,
        org_id: str,
        *,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.org_id = org_id
        self._http = http_client

    def _client(self) -> httpx.Client:
        return self._http or httpx.Client(timeout=30.0)

    def _request(
        self,
        method: str,
        url: str,
        *,
        params: list[tuple[str, str]] | None = None,
        json_body: dict[str, Any] | None = None,
        allow_not_found: bool = False,
    ) -> dict[str, Any]:
        token = access_token_for_org(self.org_id)
        owns_client = self._http is None
        client = self._client()
        try:
            response = client.request(
                method,
                url,
                params=params,
                json=json_body,
                headers={"Authorization": f"Bearer {token}"},
            )
        finally:
            if owns_client:
                client.close()
        if allow_not_found and response.status_code == 404:
            return {}
        if response.status_code >= 400:
            raise GbpApiError(
                f"Google Business Profile request failed ({response.status_code})",
                status_code=response.status_code,
            )
        if not response.content:
            return {}
        payload = response.json()
        return payload if isinstance(payload, dict) else {}

    def _pages(
        self,
        url: str,
        *,
        params: list[tuple[str, str]],
        item_key: str,
    ) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        page_token = ""
        while True:
            query = list(params)
            if page_token:
                query.append(("pageToken", page_token))
            payload = self._request("GET", url, params=query)
            items.extend(payload.get(item_key) or [])
            page_token = str(payload.get("nextPageToken") or "")
            if not page_token:
                return items

    def list_locations(self) -> list[GbpLocation]:
        accounts = self._pages(
            ACCOUNT_MANAGEMENT_URL,
            params=[("pageSize", "20")],
            item_key="accounts",
        )
        seen: set[str] = set()
        locations: list[GbpLocation] = []
        for account in accounts:
            parent = str(account.get("name") or "")
            if not parent:
                continue
            rows = self._pages(
                f"{BUSINESS_INFORMATION_URL}/{parent}/locations",
                params=[("pageSize", "100"), ("readMask", LOCATION_READ_MASK)],
                item_key="locations",
            )
            for row in rows:
                mapped = map_location(row)
                if mapped["google_name"] and mapped["google_name"] not in seen:
                    seen.add(mapped["google_name"])
                    locations.append(mapped)
        return locations

    def get_location(self, google_name: str) -> GbpLocation | None:
        name = location_resource_name(google_name)
        encoded = quote(name, safe="/")
        payload = self._request(
            "GET",
            f"{BUSINESS_INFORMATION_URL}/{encoded}",
            params=[("readMask", LOCATION_READ_MASK)],
            allow_not_found=True,
        )
        if not payload:
            return None
        return map_location(payload)

    def update_location(
        self,
        google_name: str,
        fields: dict[str, Any],
        validate_only: bool = False,
    ) -> GbpLocation:
        name = location_resource_name(google_name)
        body, update_mask = google_patch_body(fields)
        encoded = quote(name, safe="/")
        payload = self._request(
            "PATCH",
            f"{BUSINESS_INFORMATION_URL}/{encoded}",
            params=[
                ("updateMask", update_mask),
                ("validateOnly", "true" if validate_only else "false"),
            ],
            json_body=body,
        )
        if payload:
            return map_location(payload)
        current = self.get_location(name)
        if current is None:
            raise GbpApiError("Google location not found")
        return current

    def list_reviews(self, location_google_name: str | None = None) -> list[GbpReview]:
        names = (
            [location_resource_name(location_google_name)]
            if location_google_name
            else [location["google_name"] for location in self.list_locations()]
        )
        reviews: list[GbpReview] = []
        for name in names:
            encoded = quote(name, safe="/")
            rows = self._pages(
                f"{REVIEWS_URL}/{encoded}/reviews",
                params=[("pageSize", "50"), ("orderBy", "updateTime desc")],
                item_key="reviews",
            )
            reviews.extend(map_review(row, name) for row in rows)
        return reviews

    def list_daily_metrics(
        self,
        location_google_name: str | None = None,
        days: int = 30,
    ) -> list[GbpDailyMetric]:
        window = max(1, days)
        end = date.today()
        start = end - timedelta(days=window - 1)
        names = (
            [location_resource_name(location_google_name)]
            if location_google_name
            else [location["google_name"] for location in self.list_locations()]
        )
        metrics: list[GbpDailyMetric] = []
        range_params = [
            ("dailyRange.start_date.year", str(start.year)),
            ("dailyRange.start_date.month", str(start.month)),
            ("dailyRange.start_date.day", str(start.day)),
            ("dailyRange.end_date.year", str(end.year)),
            ("dailyRange.end_date.month", str(end.month)),
            ("dailyRange.end_date.day", str(end.day)),
        ]
        for name in names:
            location_id = name.split("/", 1)[1]
            params = [("dailyMetrics", metric) for metric in PERFORMANCE_METRICS]
            params.extend(range_params)
            payload = self._request(
                "GET",
                f"{PERFORMANCE_URL}/locations/{location_id}:fetchMultiDailyMetricsTimeSeries",
                params=params,
            )
            metrics.extend(map_metrics(name, payload))
        return metrics
