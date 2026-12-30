from app.ranks.base import RankProvider, RankResult
from app.ranks.mock import MockRankProvider

__all__ = ["MockRankProvider", "RankProvider", "RankResult"]


def get_rank_provider() -> RankProvider:
    return MockRankProvider()
