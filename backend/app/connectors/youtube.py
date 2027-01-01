import json
import re
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx

from app.config import get_settings
from app.connectors.base import MentionItem
from app.connectors.http import HttpRequestError, request_json

YOUTUBE_API_BASE = "https://www.googleapis.com/youtube/v3"
SEARCH_MAX_RESULTS = 5
COMMENTS_MAX_RESULTS = 20
QUOTA_REASONS = {"quotaExceeded", "dailyLimitExceeded"}
VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
CHANNEL_ID_RE = re.compile(r"^UC[A-Za-z0-9_-]{22}$")
HANDLE_RE = re.compile(r"^@[A-Za-z0-9._-]{3,30}$")
YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "youtu.be",
    "www.youtu.be",
}


class YouTubeQuotaError(RuntimeError):
    """Raised when YouTube reports that the API quota is exhausted."""


class YouTubeConnector:
    def __init__(
        self,
        api_key: str | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self.api_key = api_key if api_key is not None else get_settings().youtube_api_key
        self._client = client

    def fetch(
        self,
        query: str,
        cursor: str | None,
    ) -> tuple[list[MentionItem], str | None]:
        if not self.api_key:
            raise RuntimeError("YOUTUBE_API_KEY is required")

        state = _load_cursor(cursor)
        client = self._client or httpx.Client(timeout=20.0)
        owns_client = self._client is None
        try:
            if not state["video_ids"]:
                state["video_ids"] = self._resolve_video_ids(client, query)
                state["video_index"] = 0
                state["page_token"] = None

            if not state["video_ids"]:
                return [], None

            items, next_state = self._fetch_comment_page(client, state)
            next_cursor = None if next_state is None else json.dumps(next_state)
            return items, next_cursor
        finally:
            if owns_client:
                client.close()

    def _resolve_video_ids(self, client: httpx.Client, query: str) -> list[str]:
        kind, value = parse_youtube_target(query)
        if kind == "video":
            return [value]
        if kind == "channel":
            channel_id = self._resolve_channel_id(client, value)
            return self._search_video_ids(client, channel_id=channel_id)
        return self._search_video_ids(client, query=value)

    def _resolve_channel_id(self, client: httpx.Client, value: str) -> str:
        if CHANNEL_ID_RE.fullmatch(value):
            payload = self._get(client, "/channels", {"part": "id", "id": value, "key": self.api_key})
        elif value.startswith("user:"):
            payload = self._get(
                client,
                "/channels",
                {"part": "id", "forUsername": value[5:], "key": self.api_key},
            )
        elif value.startswith("custom:"):
            payload = self._get(
                client,
                "/search",
                {
                    "part": "snippet",
                    "type": "channel",
                    "q": value[7:],
                    "maxResults": 1,
                    "key": self.api_key,
                },
            )
            for item in payload.get("items") or []:
                channel_id = ((item.get("id") or {}).get("channelId")) or (
                    (item.get("snippet") or {}).get("channelId")
                )
                if channel_id:
                    return str(channel_id)
            raise RuntimeError(f"YouTube channel was not found: {value[7:]}")
        else:
            handle = value[1:] if value.startswith("@") else value
            payload = self._get(
                client,
                "/channels",
                {"part": "id", "forHandle": handle, "key": self.api_key},
            )

        items = payload.get("items") or []
        channel_id = (items[0] or {}).get("id") if items else None
        if not channel_id:
            raise RuntimeError(f"YouTube channel was not found: {value}")
        return str(channel_id)

    def _search_video_ids(
        self,
        client: httpx.Client,
        *,
        query: str | None = None,
        channel_id: str | None = None,
    ) -> list[str]:
        params: dict[str, Any] = {
            "part": "snippet",
            "type": "video",
            "maxResults": SEARCH_MAX_RESULTS,
            "key": self.api_key,
        }
        if channel_id:
            params["channelId"] = channel_id
            params["order"] = "date"
        else:
            params["q"] = query
        payload = self._get(client, "/search", params)
        video_ids: list[str] = []
        for item in payload.get("items") or []:
            video_id = (item.get("id") or {}).get("videoId")
            if video_id:
                video_ids.append(video_id)
        return video_ids

    def _fetch_comment_page(
        self,
        client: httpx.Client,
        state: dict[str, Any],
    ) -> tuple[list[MentionItem], dict[str, Any] | None]:
        video_ids: list[str] = list(state["video_ids"])
        video_index = int(state.get("video_index") or 0)
        if video_index >= len(video_ids):
            video_index = 0
            state["page_token"] = None

        while video_index < len(video_ids):
            video_id = video_ids[video_index]
            params: dict[str, Any] = {
                "part": "snippet",
                "videoId": video_id,
                "maxResults": COMMENTS_MAX_RESULTS,
                "textFormat": "plainText",
                "order": "time",
                "key": self.api_key,
            }
            if state.get("page_token"):
                params["pageToken"] = state["page_token"]

            try:
                payload = self._get(client, "/commentThreads", params)
            except HttpRequestError as exc:
                if _is_comments_disabled(exc):
                    video_index += 1
                    state = {
                        "video_ids": video_ids,
                        "video_index": video_index,
                        "page_token": None,
                    }
                    continue
                raise

            items = [_comment_to_item(item, video_id) for item in payload.get("items") or []]
            next_page = payload.get("nextPageToken")
            if next_page:
                return items, {
                    "video_ids": video_ids,
                    "video_index": video_index,
                    "page_token": next_page,
                }

            video_index += 1
            if video_index < len(video_ids):
                return items, {
                    "video_ids": video_ids,
                    "video_index": video_index,
                    "page_token": None,
                }
            return items, {
                "video_ids": video_ids,
                "video_index": 0,
                "page_token": None,
            }

        return [], {
            "video_ids": video_ids,
            "video_index": 0,
            "page_token": None,
        }

    def _get(
        self,
        client: httpx.Client,
        path: str,
        params: dict[str, Any],
    ) -> dict[str, Any]:
        try:
            return request_json(client, f"{YOUTUBE_API_BASE}{path}", params=params)
        except HttpRequestError as exc:
            if _is_quota_error(exc):
                raise YouTubeQuotaError(str(exc)) from exc
            raise


def parse_youtube_target(query: str) -> tuple[str, str]:
    text = (query or "").strip()
    if not text:
        raise RuntimeError("YouTube query is required")

    video_id = _extract_video_id(text)
    if video_id:
        return "video", video_id
    if _looks_like_video_url(text):
        raise RuntimeError("YouTube video URL is not valid")

    channel = _extract_channel_ref(text)
    if channel:
        return "channel", channel
    if _looks_like_channel_url(text):
        raise RuntimeError("YouTube channel URL is not valid")

    return "keyword", text


def _looks_like_video_url(text: str) -> bool:
    parsed = _parse_youtube_url(text)
    if parsed is None:
        return False
    host, path, _query = parsed
    if host.endswith("youtu.be"):
        return True
    return path.startswith(("/watch", "/shorts/", "/embed/", "/live/"))


def _looks_like_channel_url(text: str) -> bool:
    parsed = _parse_youtube_url(text)
    if parsed is None:
        return False
    _host, path, _query = parsed
    return path.startswith(("/channel/", "/@", "/c/", "/user/"))


def _extract_video_id(text: str) -> str | None:
    parsed = _parse_youtube_url(text)
    if parsed is None:
        return None
    host, path, query = parsed
    candidate = ""
    if host.endswith("youtu.be"):
        candidate = path.lstrip("/").split("/", 1)[0]
    elif path.startswith("/watch"):
        candidate = (query.get("v") or [""])[0]
    elif path.startswith(("/shorts/", "/embed/", "/live/")):
        candidate = path.split("/", 2)[2] if path.count("/") >= 2 else ""
        candidate = candidate.split("/", 1)[0]
    if VIDEO_ID_RE.fullmatch(candidate):
        return candidate
    return None


def _extract_channel_ref(text: str) -> str | None:
    if HANDLE_RE.fullmatch(text) or CHANNEL_ID_RE.fullmatch(text):
        return text
    parsed = _parse_youtube_url(text)
    if parsed is None:
        return None
    _host, path, _query = parsed
    parts = [part for part in path.split("/") if part]
    if not parts:
        return None
    if parts[0] == "channel" and len(parts) >= 2 and CHANNEL_ID_RE.fullmatch(parts[1]):
        return parts[1]
    if parts[0].startswith("@") and HANDLE_RE.fullmatch(parts[0]):
        return parts[0]
    if parts[0] == "user" and len(parts) >= 2 and parts[1]:
        return f"user:{parts[1]}"
    if parts[0] == "c" and len(parts) >= 2 and parts[1]:
        return f"custom:{parts[1]}"
    return None


def _parse_youtube_url(text: str) -> tuple[str, str, dict[str, list[str]]] | None:
    lowered = text.lower()
    if "://" in text:
        candidate = text
    elif "youtube.com" in lowered or "youtu.be" in lowered:
        candidate = f"https://{text}"
    else:
        return None
    parsed = urlparse(candidate)
    host = (parsed.hostname or "").lower()
    if host not in YOUTUBE_HOSTS:
        return None
    return host, parsed.path or "", parse_qs(parsed.query)


def _load_cursor(cursor: str | None) -> dict[str, Any]:
    if not cursor:
        return {"video_ids": [], "video_index": 0, "page_token": None}
    try:
        payload = json.loads(cursor)
    except json.JSONDecodeError:
        return {"video_ids": [], "video_index": 0, "page_token": None}
    if not isinstance(payload, dict):
        return {"video_ids": [], "video_index": 0, "page_token": None}
    video_ids = payload.get("video_ids") or []
    return {
        "video_ids": [str(video_id) for video_id in video_ids],
        "video_index": int(payload.get("video_index") or 0),
        "page_token": payload.get("page_token"),
    }


def _comment_to_item(item: dict[str, Any], video_id: str) -> MentionItem:
    snippet = ((item.get("snippet") or {}).get("topLevelComment") or {}).get("snippet") or {}
    comment_id = ((item.get("snippet") or {}).get("topLevelComment") or {}).get("id") or item.get("id")
    return {
        "external_id": str(comment_id),
        "author": snippet.get("authorDisplayName"),
        "body": snippet.get("textDisplay") or snippet.get("textOriginal"),
        "published_at": snippet.get("publishedAt"),
        "url": f"https://www.youtube.com/watch?v={video_id}&lc={comment_id}",
    }


def _error_reasons(exc: HttpRequestError) -> set[str]:
    reasons: set[str] = set()
    error = exc.payload.get("error") if isinstance(exc.payload, dict) else None
    if isinstance(error, dict):
        for item in error.get("errors") or []:
            if isinstance(item, dict) and item.get("reason"):
                reasons.add(str(item["reason"]))
        if error.get("status"):
            reasons.add(str(error["status"]))
    return reasons


def _is_quota_error(exc: HttpRequestError) -> bool:
    if exc.status_code != 403:
        return False
    reasons = _error_reasons(exc)
    if reasons & QUOTA_REASONS:
        return True
    text = str(exc).lower()
    return "quota" in text or "daily limit" in text


def _is_comments_disabled(exc: HttpRequestError) -> bool:
    return exc.status_code == 403 and (
        "commentsDisabled" in _error_reasons(exc)
        or "disabled comments" in str(exc).lower()
    )
