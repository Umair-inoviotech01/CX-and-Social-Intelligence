import json
from typing import Any

from app.connectors.base import MentionItem

SAMPLE_ITEMS: list[MentionItem] = [
    {
        "external_id": "sample-1",
        "author": "alex",
        "body": "The dashboard is fast and easy to use.",
        "published_at": "2026-01-15T10:00:00Z",
        "url": "https://example.com/mentions/sample-1",
    },
    {
        "external_id": "sample-2",
        "author": "blair",
        "body": "Search results feel incomplete this week.",
        "published_at": "2026-01-16T12:30:00Z",
        "url": "https://example.com/mentions/sample-2",
    },
    {
        "external_id": "sample-3",
        "author": "casey",
        "body": "Support answered quickly and fixed the issue.",
        "published_at": "2026-01-17T09:15:00Z",
        "url": "https://example.com/mentions/sample-3",
    },
]

PAGE_SIZE = 2


class SampleConnector:
    def fetch(
        self,
        query: str,
        cursor: str | None,
    ) -> tuple[list[MentionItem], str | None]:
        offset = _parse_offset(cursor)
        filtered = [
            item
            for item in SAMPLE_ITEMS
            if not query or query.lower() in (item["body"] or "").lower()
        ]
        page = filtered[offset : offset + PAGE_SIZE]
        next_offset = offset + len(page)
        next_cursor = str(next_offset) if next_offset < len(filtered) else None
        return page, next_cursor


def _parse_offset(cursor: str | None) -> int:
    if not cursor:
        return 0
    try:
        payload: Any = json.loads(cursor)
    except json.JSONDecodeError:
        payload = cursor
    if isinstance(payload, dict):
        return int(payload.get("offset") or 0)
    return int(payload)
