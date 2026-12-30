from app.connectors.base import Connector, MentionItem
from app.connectors.sample import SampleConnector
from app.connectors.youtube import YouTubeConnector, YouTubeQuotaError

CONNECTORS: dict[str, type[Connector]] = {
    "sample": SampleConnector,
    "youtube": YouTubeConnector,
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
    "SampleConnector",
    "YouTubeConnector",
    "YouTubeQuotaError",
    "get_connector",
]
