from typing import NotRequired, Protocol, TypedDict


class MentionItem(TypedDict):
    external_id: str
    author: str | None
    body: str | None
    published_at: str | None
    url: str | None
    source: NotRequired[str]
    item_type: NotRequired[str]
    media_links: NotRequired[list[str]]
    author_url: NotRequired[str | None]


class Connector(Protocol):
    def fetch(
        self,
        query: str,
        cursor: str | None,
    ) -> tuple[list[MentionItem], str | None]:
        """Return mention items and the cursor for the next sync page."""
