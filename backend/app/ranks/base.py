from typing import Protocol, TypedDict


class RankResult(TypedDict):
    keyword: str
    lat: float
    lng: float
    rank: int
    checked_at: str
    source: str


class RankProvider(Protocol):
    source: str

    def check_rank(
        self,
        *,
        keyword: str,
        lat: float,
        lng: float,
        location_title: str,
    ) -> RankResult:
        """Return the geo rank for one keyword at one coordinate."""
