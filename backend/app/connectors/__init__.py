from app.connectors.base import Connector, MentionItem
from app.connectors.csv_source import CsvConnector
from app.connectors.hackernews import HackerNewsConnector
from app.connectors.reddit import RedditConnector, RedditDisabledError
from app.connectors.rss import RssConnector
from app.connectors.stackexchange import StackExchangeConnector, StackExchangeQuotaError
from app.connectors.web import WebConnector
from app.connectors.youtube import YouTubeConnector, YouTubeQuotaError

CONNECTORS: dict[str, type[Connector]] = {
    "youtube": YouTubeConnector,
    "hackernews": HackerNewsConnector,
    "stackexchange": StackExchangeConnector,
    "rss": RssConnector,
    "web": WebConnector,
    "reddit": RedditConnector,
    "csv": CsvConnector,
}


def get_connector(source_type: str) -> Connector:
    connector_cls = CONNECTORS.get((source_type or "").strip().lower())
    if connector_cls is None:
        raise ValueError(f"unsupported source type: {source_type}")
    return connector_cls()


__all__ = [
    "CONNECTORS",
    "Connector",
    "MentionItem",
    "CsvConnector",
    "HackerNewsConnector",
    "RedditConnector",
    "RedditDisabledError",
    "RssConnector",
    "StackExchangeConnector",
    "StackExchangeQuotaError",
    "WebConnector",
    "YouTubeConnector",
    "YouTubeQuotaError",
    "get_connector",
]
