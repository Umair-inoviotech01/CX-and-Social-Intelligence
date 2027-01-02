import json

import httpx
import pytest

from app.connectors.hackernews import HackerNewsConnector
from app.connectors.reddit import RedditConnector, RedditDisabledError
from app.connectors.rss import RssConnector
from app.connectors.safety import UnsafeUrlError, assert_public_http_url
from app.connectors.stackexchange import StackExchangeConnector
from app.connectors.web import WebConnector, parse_web_query


def _client_factory(handler):
    transport = httpx.MockTransport(handler)
    real_client = httpx.Client

    def factory(*args, **kwargs):
        kwargs["transport"] = transport
        return real_client(*args, **kwargs)

    return factory


def test_hackernews_collects_posts_and_comments(monkeypatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/newstories.json"):
            return httpx.Response(200, json=[11])
        if path.endswith("/item/11.json"):
            return httpx.Response(
                200,
                json={
                    "id": 11,
                    "type": "story",
                    "by": "ada",
                    "time": 1700000000,
                    "title": "Coffee shop notes",
                    "url": "https://example.com/coffee",
                    "kids": [12],
                },
            )
        if path.endswith("/item/12.json"):
            return httpx.Response(
                200,
                json={
                    "id": 12,
                    "type": "comment",
                    "by": "lin",
                    "time": 1700000100,
                    "text": "Great espresso <img src='https://cdn.example.com/cup.jpg'>",
                    "parent": 11,
                },
            )
        return httpx.Response(404, json={})

    monkeypatch.setattr("app.connectors.hackernews.httpx.Client", _client_factory(handler))
    monkeypatch.setattr("app.connectors.hackernews.time.sleep", lambda *_: None)
    items, cursor = HackerNewsConnector().fetch("coffee", None)
    assert [item["external_id"] for item in items] == ["hn-11", "hn-12"]
    assert items[0]["item_type"] == "post"
    assert items[1]["item_type"] == "comment"
    assert items[1]["media_links"] == ["https://cdn.example.com/cup.jpg"]
    assert items[0]["author_url"] == "https://news.ycombinator.com/user?id=ada"
    assert json.loads(cursor)["seen"]


def test_stackexchange_collects_questions_answers_and_comments(monkeypatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/search/advanced"):
            assert request.url.params["q"] == "espresso"
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "question_id": 5,
                            "title": "Espresso grind",
                            "body": "<p>How fine?</p>",
                            "creation_date": 1700000000,
                            "link": "https://stackoverflow.com/questions/5",
                            "owner": {
                                "display_name": "sam",
                                "link": "https://stackoverflow.com/users/1/sam",
                            },
                        }
                    ],
                    "has_more": False,
                    "quota_remaining": 100,
                },
            )
        if path.endswith("/questions/5/answers"):
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "answer_id": 9,
                            "body": "<p>Fine grind</p>",
                            "creation_date": 1700000200,
                            "owner": {"display_name": "rita"},
                        }
                    ],
                    "quota_remaining": 99,
                },
            )
        if path.endswith("/questions/5/comments"):
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "comment_id": 3,
                            "post_id": 5,
                            "body": "Thanks",
                            "creation_date": 1700000300,
                            "owner": {"display_name": "sam"},
                        }
                    ],
                    "quota_remaining": 98,
                },
            )
        if path.endswith("/answers/9/comments"):
            return httpx.Response(200, json={"items": [], "quota_remaining": 97})
        return httpx.Response(404, json={"error_message": "missing"})

    monkeypatch.setattr("app.connectors.stackexchange.httpx.Client", _client_factory(handler))
    items, _cursor = StackExchangeConnector().fetch("espresso", None)
    types = {item["external_id"]: item["item_type"] for item in items}
    assert types["se-stackoverflow-q-5"] == "post"
    assert types["se-stackoverflow-a-9"] == "comment"
    assert types["se-stackoverflow-c-3"] == "comment"
    assert items[0]["url"].startswith("https://stackoverflow.com/")
    assert items[0]["author"] == "sam"
    assert items[0]["author_url"] == "https://stackoverflow.com/users/1/sam"


def test_rss_reads_blog_items(monkeypatch) -> None:
    feed = """<?xml version="1.0"?>
    <rss version="2.0"><channel>
      <item>
        <title>Shop opening</title>
        <link>https://news.example.com/shop</link>
        <guid>shop-1</guid>
        <description>Doors open &lt;img src="https://news.example.com/front.jpg"&gt;</description>
        <author>editor</author>
        <pubDate>Wed, 01 Jan 2026 12:00:00 GMT</pubDate>
      </item>
    </channel></rss>
    """

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=feed, request=request)

    monkeypatch.setattr("app.connectors.rss.httpx.Client", _client_factory(handler))
    monkeypatch.setattr(
        "app.connectors.rss.assert_public_http_url",
        lambda url, allowed_hosts=None: url,
    )
    monkeypatch.setattr(
        "app.connectors.rss.assert_redirect_chain",
        lambda urls, allowed_hosts=None: None,
    )
    items, cursor = RssConnector().fetch("https://news.example.com/rss.xml", None)
    assert items[0]["item_type"] == "blog"
    assert items[0]["external_id"] == "rss-shop-1"
    assert "https://news.example.com/front.jpg" in items[0]["media_links"]
    again, _ = RssConnector().fetch("https://news.example.com/rss.xml", cursor)
    assert again == []


def test_reddit_connector_is_disabled() -> None:
    with pytest.raises(RedditDisabledError, match="approved API credentials"):
        RedditConnector().fetch("coffee", None)


def test_web_query_and_extract(monkeypatch) -> None:
    spec = parse_web_query(
        "https://forum.example.com/thread | item=article.post | text=.body | author=.user | next=a.next"
    )
    assert spec["item"] == "article.post"
    html = """
    <html><body>
      <article class="post" id="p1">
        <span class="user">mina</span>
        <div class="body">Loved the refill <img src="/cup.png"></div>
      </article>
      <a class="next" href="/thread?page=2">Next</a>
    </body></html>
    """

    class Allow:
        def can_fetch(self, user_agent, url):
            return True

        def crawl_delay(self, user_agent):
            return 0

    monkeypatch.setattr(
        "app.connectors.web.get_settings",
        lambda: type(
            "S",
            (),
            {
                "allowed_scraper_domains": lambda self: {"forum.example.com"},
                "scraper_delay_seconds": 0,
                "scraper_timeout_ms": 1000,
                "scraper_max_pages": 1,
            },
        )(),
    )
    monkeypatch.setattr("app.connectors.web.assert_public_http_url", lambda url, allowed_hosts=None: url)
    monkeypatch.setattr("app.connectors.web._load_robots", lambda url, allowed: Allow())
    connector = WebConnector(html_fetcher=lambda url, timeout: (html, url))
    items, _ = connector.fetch(
        "https://forum.example.com/thread | item=article.post | text=.body | author=.user",
        None,
    )
    assert items[0]["author"] == "mina"
    assert "Loved the refill" in items[0]["body"]
    assert items[0]["media_links"] == ["https://forum.example.com/cup.png"]


def test_playwright_redirect_hops_include_blocked_targets() -> None:
    from app.connectors.web import _navigation_hops

    class Request:
        def __init__(self, url, redirected_from=None):
            self.url = url
            self.redirected_from = redirected_from

    class Response:
        def __init__(self, request):
            self.request = request

    hops = _navigation_hops(
        "https://forum.example.com/start",
        Response(
            Request(
                "https://www.youtube.com/watch?v=abc",
                Request("https://forum.example.com/start"),
            )
        ),
        "https://www.youtube.com/watch?v=abc",
    )
    assert "https://www.youtube.com/watch?v=abc" in hops


def test_safety_blocks_private_and_youtube() -> None:
    with pytest.raises(UnsafeUrlError):
        assert_public_http_url("http://127.0.0.1/secret")
    with pytest.raises(UnsafeUrlError):
        assert_public_http_url("https://www.youtube.com/watch?v=abc")
    with pytest.raises(UnsafeUrlError):
        assert_public_http_url("https://www.reddit.com/r/coffee")
