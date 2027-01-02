"""RSS and Atom connector for blogs and news feeds."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from xml.etree import ElementTree

import httpx

from app.connectors.base import MentionItem
from app.connectors.safety import UnsafeUrlError, assert_public_http_url, assert_redirect_chain
from app.connectors.textutil import html_to_text

MAX_ITEMS = 30
USER_AGENT = "SentimentAnalysis/1.0 (RSS reader)"
ATOM_NS = {"atom": "http://www.w3.org/2005/Atom"}


class RssConnector:
    source_name = "rss"

    def fetch(
        self,
        query: str,
        cursor: str | None,
    ) -> tuple[list[MentionItem], str | None]:
        feed_url = (query or "").strip()
        assert_public_http_url(feed_url)
        seen = set(_parse_cursor(cursor).get("seen") or [])
        xml_text, final_url = _download_feed(feed_url)
        items = _parse_feed(xml_text, final_url)
        fresh = [item for item in items if item["external_id"] not in seen]
        for item in fresh:
            seen.add(item["external_id"])
        return fresh[:MAX_ITEMS], json.dumps({"seen": list(seen)[-300:]})


def _parse_cursor(cursor: str | None) -> dict[str, Any]:
    if not cursor:
        return {}
    try:
        payload = json.loads(cursor)
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _download_feed(url: str) -> tuple[str, str]:
    with httpx.Client(timeout=20.0, follow_redirects=True, headers={"User-Agent": USER_AGENT}) as client:
        response = client.get(url)
        chain = [str(item.url) for item in response.history] + [str(response.url)]
        assert_redirect_chain(chain)
        response.raise_for_status()
        return response.text, str(response.url)


def _parse_feed(xml_text: str, base_url: str) -> list[MentionItem]:
    try:
        root = ElementTree.fromstring(xml_text)
    except ElementTree.ParseError as exc:
        raise ValueError("feed is not valid XML") from exc
    tag = _local(root.tag)
    if tag == "rss" or root.find("channel") is not None:
        return _parse_rss(root, base_url)
    if tag == "feed":
        return _parse_atom(root, base_url)
    raise ValueError("feed must be RSS or Atom")


def _parse_rss(root: ElementTree.Element, base_url: str) -> list[MentionItem]:
    channel = root.find("channel")
    nodes = channel.findall("item") if channel is not None else root.findall("item")
    items: list[MentionItem] = []
    for node in nodes:
        title = _text(node.find("title"))
        link = _text(node.find("link")) or base_url
        guid = _text(node.find("guid")) or link or title
        description = _text(node.find("description"))
        body, media = html_to_text(" ".join(part for part in (title, description) if part), base_url=link)
        for enclosure in node.findall("enclosure"):
            href = enclosure.attrib.get("url")
            if href:
                media.append(href)
        author = _text(node.find("author")) or _text(node.find("{http://purl.org/dc/elements/1.1/}creator"))
        items.append(
            {
                "external_id": f"rss-{guid}",
                "source": "rss",
                "item_type": "blog",
                "author": author or None,
                "body": body,
                "published_at": _parse_date(_text(node.find("pubDate"))),
                "url": link,
                "media_links": _unique(media),
            }
        )
    return items


def _parse_atom(root: ElementTree.Element, base_url: str) -> list[MentionItem]:
    items: list[MentionItem] = []
    for node in root.findall("atom:entry", ATOM_NS) or root.findall("entry"):
        title = _text(node.find("atom:title", ATOM_NS)) or _text(node.find("title"))
        link = _atom_link(node) or base_url
        guid = _text(node.find("atom:id", ATOM_NS)) or _text(node.find("id")) or link
        summary = (
            _text(node.find("atom:content", ATOM_NS))
            or _text(node.find("atom:summary", ATOM_NS))
            or _text(node.find("content"))
            or _text(node.find("summary"))
        )
        body, media = html_to_text(" ".join(part for part in (title, summary) if part), base_url=link)
        author_node = node.find("atom:author", ATOM_NS) or node.find("author")
        author = None
        if author_node is not None:
            author = _text(author_node.find("atom:name", ATOM_NS)) or _text(author_node.find("name"))
        published = _text(node.find("atom:updated", ATOM_NS)) or _text(node.find("atom:published", ATOM_NS))
        items.append(
            {
                "external_id": f"rss-{guid}",
                "source": "rss",
                "item_type": "blog",
                "author": author,
                "body": body,
                "published_at": _parse_date(published),
                "url": link,
                "media_links": _unique(media),
            }
        )
    return items


def _atom_link(node: ElementTree.Element) -> str:
    for link in list(node.findall("atom:link", ATOM_NS)) + list(node.findall("link")):
        href = link.attrib.get("href") or (link.text or "")
        rel = link.attrib.get("rel", "alternate")
        if href and rel in {"alternate", ""}:
            return href.strip()
    return ""


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _text(node: ElementTree.Element | None) -> str:
    if node is None or node.text is None:
        return ""
    return node.text.strip()


def _parse_date(value: str) -> str | None:
    text = (value or "").strip()
    if not text:
        return None
    try:
        parsed = parsedate_to_datetime(text)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.isoformat()
    except (TypeError, ValueError, IndexError):
        pass
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        return parsed.isoformat()
    except ValueError:
        return None


def _unique(values: list[str]) -> list[str]:
    seen: list[str] = []
    for value in values:
        if value and value not in seen:
            seen.append(value)
    return seen


# Imported by tests that want to assert blocked feeds.
__all__ = ["RssConnector", "UnsafeUrlError"]
