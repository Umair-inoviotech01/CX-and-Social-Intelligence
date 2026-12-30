import json
from typing import Any

import httpx

from app.config import get_settings
from app.connectors.base import MentionItem
from app.connectors.http import HttpRequestError, request_json

YOUTUBE_API_BASE = "https://www.googleapis.com/youtube/v3"
SEARCH_MAX_RESULTS = 5
COMMENTS_MAX_RESULTS = 20
QUOTA_REASONS = {"quotaExceeded", "dailyLimitExceeded"}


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
                state["video_ids"] = self._search_video_ids(client, query)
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

    def _search_video_ids(self, client: httpx.Client, query: str) -> list[str]:
        payload = self._get(
            client,
            "/search",
            {
                "part": "snippet",
                "type": "video",
                "q": query,
                "maxResults": SEARCH_MAX_RESULTS,
                "key": self.api_key,
            },
        )
        video_ids: list[str] = []
        for item in payload.get("items") or []:
            video_id = ((item.get("id") or {}).get("videoId"))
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
