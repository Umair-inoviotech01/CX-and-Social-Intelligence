import json

import httpx
import pytest

from app.connectors import get_connector
from app.connectors.http import request_json
from app.connectors.sample import SAMPLE_ITEMS, SampleConnector
from app.connectors.youtube import YouTubeConnector, YouTubeQuotaError, parse_youtube_target


def test_get_connector_selects_source_type() -> None:
    assert isinstance(get_connector("sample"), SampleConnector)
    assert isinstance(get_connector("youtube"), YouTubeConnector)
    with pytest.raises(ValueError):
        get_connector("unknown")


def test_sample_connector_returns_fixed_items_and_cursor() -> None:
    connector = SampleConnector()
    items, next_cursor = connector.fetch("", None)
    assert [item["external_id"] for item in items] == ["sample-1", "sample-2"]
    assert next_cursor == "2"
    for item in items:
        assert set(item) == {"external_id", "author", "body", "published_at", "url"}

    rest, done = connector.fetch("", next_cursor)
    assert [item["external_id"] for item in rest] == ["sample-3"]
    assert done is None
    assert SAMPLE_ITEMS[0]["author"] == "alex"


def _youtube_transport(handler):
    return httpx.MockTransport(handler)


def test_youtube_searches_videos_then_fetches_comments() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url.path))
        assert "key=test-key" in str(request.url)
        if request.url.path.endswith("/search"):
            return httpx.Response(
                200,
                json={"items": [{"id": {"videoId": "vid1"}}]},
            )
        if request.url.path.endswith("/commentThreads"):
            assert request.url.params["videoId"] == "vid1"
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "thread-1",
                            "snippet": {
                                "topLevelComment": {
                                    "id": "comment-1",
                                    "snippet": {
                                        "authorDisplayName": "riley",
                                        "textDisplay": "Loved this video",
                                        "publishedAt": "2026-02-01T00:00:00Z",
                                    },
                                }
                            },
                        }
                    ]
                },
            )
        return httpx.Response(404, json={"error": {"message": "not found"}})

    client = httpx.Client(transport=_youtube_transport(handler))
    connector = YouTubeConnector(api_key="test-key", client=client)
    items, next_cursor = connector.fetch("acme", None)

    assert calls == ["/youtube/v3/search", "/youtube/v3/commentThreads"]
    assert items == [
        {
            "external_id": "comment-1",
            "author": "riley",
            "body": "Loved this video",
            "published_at": "2026-02-01T00:00:00Z",
            "url": "https://www.youtube.com/watch?v=vid1&lc=comment-1",
        }
    ]
    cached = json.loads(next_cursor)
    assert cached["video_ids"] == ["vid1"]


def test_youtube_uses_cached_video_ids_and_skips_search() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path.endswith("/search"):
            raise AssertionError("search.list should not be called when video IDs are cached")
        return httpx.Response(200, json={"items": []})

    client = httpx.Client(transport=_youtube_transport(handler))
    connector = YouTubeConnector(api_key="test-key", client=client)
    cursor = json.dumps({"video_ids": ["cached-1"], "video_index": 0, "page_token": None})
    items, _ = connector.fetch("acme", cursor)

    assert items == []
    assert calls == ["/youtube/v3/commentThreads"]


def test_youtube_retries_429_and_5xx_with_backoff(monkeypatch) -> None:
    sleeps: list[float] = []
    monkeypatch.setattr("app.connectors.http.time.sleep", lambda seconds: sleeps.append(seconds))
    attempts = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        attempts["count"] += 1
        if attempts["count"] == 1:
            return httpx.Response(429, json={"error": {"message": "rate limited"}})
        if attempts["count"] == 2:
            return httpx.Response(503, json={"error": {"message": "unavailable"}})
        return httpx.Response(200, json={"ok": True})

    client = httpx.Client(transport=_youtube_transport(handler))
    payload = request_json(client, "https://youtube.googleapis.com/youtube/v3/search", params={})
    assert payload == {"ok": True}
    assert attempts["count"] == 3
    assert sleeps == [0.5, 1.0]


def _comment_payload(video_id: str = "vid1") -> dict:
    return {
        "items": [
            {
                "id": "thread-1",
                "snippet": {
                    "topLevelComment": {
                        "id": "comment-1",
                        "snippet": {
                            "authorDisplayName": "riley",
                            "textDisplay": "Loved this video",
                            "publishedAt": "2026-02-01T00:00:00Z",
                        },
                    }
                },
            }
        ]
    }


def test_parse_youtube_target_detects_keyword_channel_and_video() -> None:
    assert parse_youtube_target("coffee shop reviews") == ("keyword", "coffee shop reviews")
    assert parse_youtube_target("@northstarcoffee") == ("channel", "@northstarcoffee")
    assert parse_youtube_target("UCabcdefghijklmnopqrstuv") == (
        "channel",
        "UCabcdefghijklmnopqrstuv",
    )
    assert parse_youtube_target("https://www.youtube.com/@northstarcoffee") == (
        "channel",
        "@northstarcoffee",
    )
    assert parse_youtube_target("https://www.youtube.com/watch?v=dQw4w9wgGcQ") == (
        "video",
        "dQw4w9wgGcQ",
    )
    assert parse_youtube_target("https://youtu.be/dQw4w9wgGcQ") == ("video", "dQw4w9wgGcQ")
    assert parse_youtube_target("https://www.youtube.com/shorts/dQw4w9wgGcQ") == (
        "video",
        "dQw4w9wgGcQ",
    )


def test_youtube_channel_handle_resolves_then_fetches_comments() -> None:
    calls: list[tuple[str, dict[str, str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.url.path, dict(request.url.params)))
        if request.url.path.endswith("/channels"):
            assert request.url.params["forHandle"] == "northstarcoffee"
            return httpx.Response(200, json={"items": [{"id": "UCabcdefghijklmnopqrstuv"}]})
        if request.url.path.endswith("/search"):
            assert request.url.params["channelId"] == "UCabcdefghijklmnopqrstuv"
            assert "q" not in request.url.params
            return httpx.Response(200, json={"items": [{"id": {"videoId": "chanvid1"}}]})
        if request.url.path.endswith("/commentThreads"):
            assert request.url.params["videoId"] == "chanvid1"
            return httpx.Response(200, json=_comment_payload("chanvid1"))
        return httpx.Response(404, json={"error": {"message": "not found"}})

    client = httpx.Client(transport=_youtube_transport(handler))
    connector = YouTubeConnector(api_key="test-key", client=client)
    items, next_cursor = connector.fetch("@northstarcoffee", None)

    assert [path for path, _params in calls] == [
        "/youtube/v3/channels",
        "/youtube/v3/search",
        "/youtube/v3/commentThreads",
    ]
    assert items[0]["url"] == "https://www.youtube.com/watch?v=chanvid1&lc=comment-1"
    cached = json.loads(next_cursor)
    assert cached["video_ids"] == ["chanvid1"]


def test_youtube_video_url_skips_search_and_fetches_comments() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path.endswith("/search") or request.url.path.endswith("/channels"):
            raise AssertionError("video URLs should skip channel lookup and search")
        if request.url.path.endswith("/commentThreads"):
            assert request.url.params["videoId"] == "dQw4w9wgGcQ"
            return httpx.Response(200, json=_comment_payload("dQw4w9wgGcQ"))
        return httpx.Response(404, json={"error": {"message": "not found"}})

    client = httpx.Client(transport=_youtube_transport(handler))
    connector = YouTubeConnector(api_key="test-key", client=client)
    items, next_cursor = connector.fetch("https://www.youtube.com/watch?v=dQw4w9wgGcQ", None)

    assert calls == ["/youtube/v3/commentThreads"]
    assert items[0]["external_id"] == "comment-1"
    cached = json.loads(next_cursor)
    assert cached["video_ids"] == ["dQw4w9wgGcQ"]


def test_youtube_rejects_invalid_video_url() -> None:
    connector = YouTubeConnector(api_key="test-key", client=httpx.Client(transport=_youtube_transport(lambda request: httpx.Response(500))))
    with pytest.raises(RuntimeError, match="video URL is not valid"):
        connector.fetch("https://www.youtube.com/watch?v=short", None)


def test_youtube_stops_and_reports_quota_errors() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            json={
                "error": {
                    "message": "The request cannot be completed because you have exceeded your quota.",
                    "errors": [{"reason": "quotaExceeded"}],
                }
            },
        )

    client = httpx.Client(transport=_youtube_transport(handler))
    connector = YouTubeConnector(api_key="test-key", client=client)
    with pytest.raises(YouTubeQuotaError, match="quota"):
        connector.fetch("acme", None)
