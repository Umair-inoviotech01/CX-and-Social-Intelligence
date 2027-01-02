"""Playwright connector for allowlisted niche forums and blogs.

Honors robots.txt, delays, and timeouts. Does not log in, solve CAPTCHAs, or
bypass blocks. youtube.com, reddit.com, and private networks are blocked,
including after redirects.
"""

from __future__ import annotations

import json
import time
from typing import Any, Callable
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx

from app.config import get_settings
from app.connectors.base import MentionItem
from app.connectors.safety import (
    UnsafeUrlError,
    assert_public_http_url,
    assert_redirect_chain,
)
from app.connectors.textutil import html_to_text

USER_AGENT = "SentimentAnalysisBot/1.0"
HtmlFetcher = Callable[[str, int], tuple[str, str]]


class WebConnector:
    source_name = "web"

    def __init__(self, html_fetcher: HtmlFetcher | None = None) -> None:
        self.html_fetcher = html_fetcher

    def fetch(
        self,
        query: str,
        cursor: str | None,
    ) -> tuple[list[MentionItem], str | None]:
        spec = parse_web_query(query)
        settings = get_settings()
        allowed = settings.allowed_scraper_domains()
        if not allowed:
            raise ValueError("SCRAPER_ALLOWED_DOMAINS is empty")
        start_url = spec["url"]
        assert_public_http_url(start_url, allowed_hosts=allowed)
        robots = _load_robots(start_url, allowed)
        delay = max(settings.scraper_delay_seconds, robots.crawl_delay(USER_AGENT) or 0)
        timeout_ms = settings.scraper_timeout_ms
        max_pages = min(int(spec.get("pages") or settings.scraper_max_pages), settings.scraper_max_pages)
        seen = set(_parse_cursor(cursor).get("seen") or [])
        items: list[MentionItem] = []
        url = start_url
        fetcher = self.html_fetcher or _playwright_fetch
        for page_number in range(max_pages):
            if not robots.can_fetch(USER_AGENT, url):
                raise RuntimeError(f"robots.txt disallows {url}")
            if page_number:
                time.sleep(delay)
            html, final_url = fetcher(url, timeout_ms)
            assert_public_http_url(final_url, allowed_hosts=allowed)
            _reject_challenge(html)
            page_items, next_url = extract_items(html, final_url, spec)
            for item in page_items:
                if item["external_id"] not in seen:
                    items.append(item)
                    seen.add(item["external_id"])
            if not next_url:
                break
            url = urljoin(final_url, next_url)
            assert_public_http_url(url, allowed_hosts=allowed)
        return items, json.dumps({"seen": list(seen)[-300:]})


def parse_web_query(query: str) -> dict[str, str]:
    text = (query or "").strip()
    if not text:
        raise ValueError("web query is required")
    if text.startswith("{"):
        payload = json.loads(text)
        if not isinstance(payload, dict) or not payload.get("url"):
            raise ValueError("web JSON query needs a url")
        return {str(key): str(value) for key, value in payload.items() if value is not None}
    parts = [part.strip() for part in text.split("|")]
    spec = {"url": parts[0], "item": "article", "text": "", "author": "", "date": "", "next": "", "type": "blog"}
    for part in parts[1:]:
        if "=" not in part:
            continue
        key, value = part.split("=", 1)
        spec[key.strip()] = value.strip()
    if not spec["url"].startswith("http"):
        raise ValueError("web query must start with an http(s) URL")
    return spec


def extract_items(html: str, page_url: str, spec: dict[str, str]) -> tuple[list[MentionItem], str | None]:
    item_selector = spec.get("item") or "article"
    text_selector = spec.get("text") or ""
    author_selector = spec.get("author") or ""
    date_selector = spec.get("date") or ""
    next_selector = spec.get("next") or ""
    item_type = spec.get("type") or "blog"
    if item_type not in {"post", "comment", "feedback", "blog"}:
        item_type = "blog"

    root = _parse_html(html)
    items: list[MentionItem] = []
    for index, block in enumerate(_select(root, item_selector)):
        source = _select(block, text_selector)[0] if text_selector and _select(block, text_selector) else block
        body, media = html_to_text(source.inner_html(), base_url=page_url)
        for media_node in _select(block, "img") + _select(block, "source") + _select(block, "video") + _select(block, "audio"):
            src = media_node.attrs.get("src")
            if src:
                media.append(urljoin(page_url, src))
        href = block.attrs.get("href") or ""
        if not href:
            links = [node for node in _select(block, "a") if node.attrs.get("href")]
            if links:
                href = links[0].attrs["href"]
        author = None
        if author_selector:
            authors = _select(block, author_selector)
            if authors:
                author = authors[0].text() or None
        published = None
        if date_selector:
            dates = _select(block, date_selector)
            if dates:
                published = dates[0].attrs.get("datetime") or dates[0].text() or None
        link = urljoin(page_url, href or page_url)
        external = block.attrs.get("id") or f"{link}#{index}"
        unique_media: list[str] = []
        for value in media:
            if value and value not in unique_media:
                unique_media.append(value)
        items.append(
            {
                "external_id": f"web-{external}",
                "source": "web",
                "item_type": item_type,
                "author": author,
                "body": body,
                "published_at": published,
                "url": link,
                "media_links": unique_media,
            }
        )
    next_href = None
    if next_selector:
        matches = _select(root, next_selector)
        if matches:
            next_href = matches[0].attrs.get("href")
    return items, next_href


class _HtmlNode:
    def __init__(self, tag: str, attrs: dict[str, str] | None = None) -> None:
        self.tag = tag
        self.attrs = attrs or {}
        self.children: list[_HtmlNode | str] = []

    def text(self) -> str:
        parts: list[str] = []
        for child in self.children:
            if isinstance(child, str):
                if child.strip():
                    parts.append(child.strip())
            elif child.tag not in {"script", "style"}:
                value = child.text()
                if value:
                    parts.append(value)
        return " ".join(parts).strip()

    def inner_html(self) -> str:
        chunks: list[str] = []
        for child in self.children:
            if isinstance(child, str):
                chunks.append(child)
                continue
            attrs = "".join(f' {key}="{value}"' for key, value in child.attrs.items())
            chunks.append(f"<{child.tag}{attrs}>{child.inner_html()}</{child.tag}>")
        return "".join(chunks)

    def walk(self) -> list["_HtmlNode"]:
        nodes = [self]
        for child in self.children:
            if isinstance(child, _HtmlNode):
                nodes.extend(child.walk())
        return nodes


def _parse_html(html: str) -> _HtmlNode:
    from html.parser import HTMLParser

    root = _HtmlNode("document")
    stack = [root]
    void = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "wbr"}

    class Parser(HTMLParser):
        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            node = _HtmlNode(tag, {key: value or "" for key, value in attrs})
            stack[-1].children.append(node)
            if tag not in void:
                stack.append(node)

        def handle_endtag(self, tag: str) -> None:
            for index in range(len(stack) - 1, 0, -1):
                if stack[index].tag == tag:
                    del stack[index:]
                    break

        def handle_data(self, data: str) -> None:
            if data:
                stack[-1].children.append(data)

    parser = Parser()
    parser.feed(html)
    parser.close()
    return root


def _select(root: _HtmlNode, selector: str) -> list[_HtmlNode]:
    selector = (selector or "").strip()
    if not selector:
        return []
    parts = selector.split()
    current = [root]
    for part in parts:
        nxt: list[_HtmlNode] = []
        for node in current:
            for candidate in node.walk():
                if candidate is node and node.tag == "document":
                    continue
                if candidate is not node or len(parts) == 1:
                    if _node_matches(candidate, part) and candidate not in nxt:
                        nxt.append(candidate)
        current = nxt
    return current


def _node_matches(node: _HtmlNode, selector: str) -> bool:
    classes = set((node.attrs.get("class") or "").split())
    element_id = node.attrs.get("id") or ""
    if selector.startswith("."):
        return selector[1:] in classes
    if selector.startswith("#"):
        return selector[1:] == element_id
    if "." in selector:
        name, class_name = selector.split(".", 1)
        return node.tag == name and class_name in classes
    if "#" in selector:
        name, wanted_id = selector.split("#", 1)
        return node.tag == name and element_id == wanted_id
    return node.tag == selector


def _parse_cursor(cursor: str | None) -> dict[str, Any]:
    if not cursor:
        return {}
    try:
        payload = json.loads(cursor)
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _load_robots(url: str, allowed: set[str]) -> RobotFileParser:
    parsed = urlparse(url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    assert_public_http_url(robots_url, allowed_hosts=allowed)
    parser = RobotFileParser()
    parser.set_url(robots_url)
    try:
        with httpx.Client(timeout=10.0, follow_redirects=True, headers={"User-Agent": USER_AGENT}) as client:
            response = client.get(robots_url)
            chain = [str(item.url) for item in response.history] + [str(response.url)]
            for hop in chain:
                assert_public_http_url(hop, allowed_hosts=allowed)
            if response.status_code >= 500:
                raise RuntimeError("robots.txt could not be read")
            if response.status_code >= 400:
                parser.parse([])
            else:
                parser.parse(response.text.splitlines())
    except UnsafeUrlError:
        raise
    except httpx.HTTPError as exc:
        raise RuntimeError(f"robots.txt could not be read: {exc}") from exc
    return parser


def _reject_challenge(html: str) -> None:
    lowered = html.lower()
    markers = ("captcha", "hcaptcha", "recaptcha", "cf-challenge", "attention required")
    if any(marker in lowered for marker in markers):
        raise RuntimeError("page looks blocked or gated; login and CAPTCHA bypass are not supported")
    if 'type="password"' in lowered or "type='password'" in lowered:
        raise RuntimeError("login pages are not supported")


def _playwright_fetch(url: str, timeout_ms: int) -> tuple[str, str]:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError("Playwright is not installed") from exc
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(user_agent=USER_AGENT)
        page = context.new_page()
        page.set_default_timeout(timeout_ms)
        page.set_default_navigation_timeout(timeout_ms)
        response = page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
        final_url = page.url
        html = page.content()
        hops = _navigation_hops(url, response, final_url)
        browser.close()
    if response is not None and response.status >= 400:
        raise RuntimeError(f"page returned HTTP {response.status}")
    assert_redirect_chain(hops, allowed_hosts=get_settings().allowed_scraper_domains())
    return html, final_url


def _navigation_hops(start_url: str, response: Any, final_url: str) -> list[str]:
    hops = [start_url]
    request = getattr(response, "request", None) if response is not None else None
    chain: list[str] = []
    while request is not None:
        chain.append(str(request.url))
        request = getattr(request, "redirected_from", None)
    hops.extend(reversed(chain))
    hops.append(final_url)
    unique: list[str] = []
    for hop in hops:
        if hop and hop not in unique:
            unique.append(hop)
    return unique
