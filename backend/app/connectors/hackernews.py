"""Official Hacker News Firebase API connector.

Docs: https://github.com/HackerNews/API
Base: https://hacker-news.firebaseio.com/v0/
The official API currently publishes no rate limit. This connector still caps
each sync and pauses between item reads. Keyword search is local because the
official API has no search endpoint.
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from typing import Any

import httpx

from app.connectors.base import MentionItem
from app.connectors.textutil import html_to_text

HN_API_BASE = "https://hacker-news.firebaseio.com/v0"
HN_ITEM_URL = "https://news.ycombinator.com/item?id={item_id}"
STORY_SCAN_LIMIT = 25
COMMENT_SCAN_LIMIT = 8
REQUEST_PAUSE_SECONDS = 0.15
USER_AGENT = "SentimentAnalysis/1.0 (Hacker News official API)"


class HackerNewsConnector:
    source_name = "hackernews"

    def fetch(
        self,
        query: str,
        cursor: str | None,
    ) -> tuple[list[MentionItem], str | None]:
        target = (query or "").strip()
        if not target:
            raise ValueError("Hacker News query is required")
        state = _parse_cursor(cursor)
        with httpx.Client(timeout=20.0, headers={"User-Agent": USER_AGENT}) as client:
            if target.lower().startswith("item:"):
                item_id = target.split(":", 1)[1].strip()
                items = _collect_item_thread(client, item_id)
                return items, json.dumps({"seen": [item["external_id"] for item in items]})
            story_ids = _story_ids(client, target)
            items: list[MentionItem] = []
            seen = set(state.get("seen") or [])
            keyword = "" if target.lower() in {"new", "top", "best"} else target.lower()
            for story_id in story_ids[:STORY_SCAN_LIMIT]:
                story = _get_item(client, story_id)
                if not story:
                    continue
                story_item = _to_mention(story)
                story_matches = _matches(story_item, keyword)
                if story_matches and story_item["external_id"] not in seen:
                    items.append(story_item)
                    seen.add(story_item["external_id"])
                for kid in (story.get("kids") or [])[:COMMENT_SCAN_LIMIT]:
                    comment = _get_item(client, kid)
                    if not comment:
                        continue
                    mention = _to_mention(comment)
                    if (story_matches or _matches(mention, keyword)) and mention[
                        "external_id"
                    ] not in seen:
                        items.append(mention)
                        seen.add(mention["external_id"])
            next_cursor = json.dumps({"seen": list(seen)[-200:]})
            return items, next_cursor


def _parse_cursor(cursor: str | None) -> dict[str, Any]:
    if not cursor:
        return {}
    try:
        payload = json.loads(cursor)
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _get_json(client: httpx.Client, path: str) -> Any:
    time.sleep(REQUEST_PAUSE_SECONDS)
    response = client.get(f"{HN_API_BASE}{path}")
    response.raise_for_status()
    return response.json()


def _get_item(client: httpx.Client, item_id: int | str) -> dict[str, Any] | None:
    payload = _get_json(client, f"/item/{item_id}.json")
    if not isinstance(payload, dict):
        return None
    if payload.get("deleted") or payload.get("dead"):
        return None
    return payload


def _story_ids(client: httpx.Client, query: str) -> list[int]:
    listing = "newstories"
    lowered = query.lower()
    if lowered == "top":
        listing = "topstories"
    elif lowered == "best":
        listing = "beststories"
    payload = _get_json(client, f"/{listing}.json")
    if not isinstance(payload, list):
        return []
    return [int(item) for item in payload if str(item).isdigit()]


def _collect_item_thread(client: httpx.Client, item_id: str) -> list[MentionItem]:
    if not item_id.isdigit():
        raise ValueError("Hacker News item id must be numeric")
    root = _get_item(client, item_id)
    if root is None:
        return []
    items = [_to_mention(root)]
    for kid in (root.get("kids") or [])[:COMMENT_SCAN_LIMIT]:
        comment = _get_item(client, kid)
        if comment:
            items.append(_to_mention(comment))
    return items


def _to_mention(item: dict[str, Any]) -> MentionItem:
    item_id = str(item["id"])
    item_kind = str(item.get("type") or "")
    title, _ = html_to_text(item.get("title"), base_url=HN_ITEM_URL.format(item_id=item_id))
    text, media = html_to_text(item.get("text"), base_url=HN_ITEM_URL.format(item_id=item_id))
    body = " ".join(part for part in (title, text) if part).strip()
    published = None
    if item.get("time") is not None:
        published = datetime.fromtimestamp(int(item["time"]), tz=timezone.utc).isoformat()
    mention_type = "comment" if item_kind == "comment" else "post"
    story_url = item.get("url")
    page_url = HN_ITEM_URL.format(item_id=item_id)
    return {
        "external_id": f"hn-{item_id}",
        "source": "hackernews",
        "item_type": mention_type,
        "author": item.get("by"),
        "body": body,
        "published_at": published,
        "url": page_url if mention_type == "comment" or not story_url else str(story_url),
        "media_links": media,
        "author_url": (
            f"https://news.ycombinator.com/user?id={item['by']}" if item.get("by") else None
        ),
    }


def _matches(item: MentionItem, keyword: str) -> bool:
    if not keyword:
        return True
    haystack = f"{item.get('author') or ''} {item.get('body') or ''}".lower()
    return keyword in haystack
