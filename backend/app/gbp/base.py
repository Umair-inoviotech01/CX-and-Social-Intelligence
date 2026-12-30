from typing import Any, Protocol, TypedDict


class GbpLocation(TypedDict):
    google_name: str
    parent_google_name: str | None
    level: str
    title: str
    address: str | None
    phone: str | None
    website: str | None
    hours: dict[str, Any]
    category: str | None
    description: str | None
    lat: float | None
    lng: float | None
    verified: bool


class GbpReview(TypedDict):
    google_name: str
    location_google_name: str
    rating: int
    comment: str | None
    author: str | None
    created_at: str
    status: str


class GbpDailyMetric(TypedDict):
    location_google_name: str
    date: str
    metric: str
    value: float


class GbpClient(Protocol):
    def list_locations(self) -> list[GbpLocation]:
        """Return Google Business Profile locations."""

    def list_reviews(self, location_google_name: str | None = None) -> list[GbpReview]:
        """Return reviews, optionally filtered to one location."""

    def list_daily_metrics(
        self,
        location_google_name: str | None = None,
        days: int = 30,
    ) -> list[GbpDailyMetric]:
        """Return daily metrics for the requested window."""

    def get_location(self, google_name: str) -> GbpLocation | None:
        """Return one Google location by resource name."""

    def update_location(
        self,
        google_name: str,
        fields: dict[str, Any],
        validate_only: bool = False,
    ) -> GbpLocation:
        """Patch selected Google location fields and return the updated location."""
