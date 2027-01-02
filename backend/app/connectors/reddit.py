"""Disabled Reddit connector.

Live Reddit collection needs approved API credentials. Until those exist,
import mentions from a CSV file.
"""

from app.connectors.base import MentionItem


class RedditDisabledError(RuntimeError):
    """Raised because Reddit API access is not approved."""


class RedditConnector:
    source_name = "reddit"

    def fetch(
        self,
        query: str,
        cursor: str | None,
    ) -> tuple[list[MentionItem], str | None]:
        raise RedditDisabledError(
            "Reddit needs approved API credentials. Import a CSV file meanwhile."
        )
