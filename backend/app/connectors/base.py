from typing import Protocol, TypedDict


class MentionItem(TypedDict):
    external_id: str
    author: str | None
    body: str | None
    published_at: str | None
    url: str | None


class Connector(Protocol):
    def fetch(
        self,
        query: str,
        cursor: str | None,
    ) -> tuple[list[MentionItem], str | None]:
        """Return mention items and the cursor for the next sync page."""
