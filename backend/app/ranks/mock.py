from datetime import datetime, timezone
from hashlib import sha256

from app.ranks.base import RankResult


class MockRankProvider:
    source = "mock"

    def check_rank(
        self,
        *,
        keyword: str,
        lat: float,
        lng: float,
        location_title: str,
    ) -> RankResult:
        digest = sha256(
            f"{location_title}|{keyword}|{lat:.4f}|{lng:.4f}".encode("utf-8")
        ).hexdigest()
        rank = (int(digest[:8], 16) % 10) + 1
        return {
            "keyword": keyword,
            "lat": lat,
            "lng": lng,
            "rank": rank,
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "source": self.source,
        }
