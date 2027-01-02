"""Official Stack Exchange API 2.3 connector.

Docs: https://api.stackexchange.com/docs
Search: GET /2.3/search/advanced?q=&site=
Throttle: honor `backoff`; stay under 30 requests/second; do not repeat the
same request more than once a minute. Unauthenticated quota is shared per IP;
a registered key raises the daily quota (default 10,000 with a key).
Attribution: each question, answer, and comment keeps author, post URL, and
CC BY-SA. The UI must show that the content comes from Stack Exchange.
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from typing import Any

import httpx

from app.config import get_settings
from app.connectors.base import MentionItem
from app.connectors.textutil import html_to_text

SE_API_BASE = "https://api.stackexchange.com/2.3"
PAGE_SIZE = 5
USER_AGENT = "SentimentAnalysis/1.0 (Stack Exchange API)"


class StackExchangeQuotaError(RuntimeError):
    """Raised when the Stack Exchange daily quota is exhausted."""


class StackExchangeConnector:
    source_name = "stackexchange"

    def fetch(
        self,
        query: str,
        cursor: str | None,
    ) -> tuple[list[MentionItem], str | None]:
        site, text = _parse_query(query)
        if not text:
            raise ValueError("Stack Exchange query is required")
        state = _parse_cursor(cursor)
        settings = get_settings()
        params: dict[str, Any] = {
            "site": site,
            "q": text,
            "order": "desc",
            "sort": "creation",
            "pagesize": PAGE_SIZE,
            "page": int(state.get("page") or 1),
            "filter": "withbody",
        }
        if settings.stackexchange_key:
            params["key"] = settings.stackexchange_key
        if state.get("fromdate"):
            params["fromdate"] = int(state["fromdate"])

        with httpx.Client(timeout=20.0, headers={"User-Agent": USER_AGENT}) as client:
            questions = _get(client, "/search/advanced", params)
            items: list[MentionItem] = []
            question_ids: list[str] = []
            newest = int(state.get("fromdate") or 0)
            for question in questions.get("items") or []:
                mention = _question_mention(question, site)
                items.append(mention)
                question_ids.append(str(question["question_id"]))
                newest = max(newest, int(question.get("creation_date") or 0))
            if question_ids:
                ids = ";".join(question_ids)
                answers = _get(
                    client,
                    f"/questions/{ids}/answers",
                    {"site": site, "filter": "withbody", "pagesize": 20, **_key_param()},
                )
                answer_ids: list[str] = []
                for answer in answers.get("items") or []:
                    items.append(_answer_mention(answer, site))
                    answer_ids.append(str(answer["answer_id"]))
                comments = _get(
                    client,
                    f"/questions/{ids}/comments",
                    {"site": site, "filter": "withbody", "pagesize": 20, **_key_param()},
                )
                for comment in comments.get("items") or []:
                    items.append(_comment_mention(comment, site))
                if answer_ids:
                    answer_comments = _get(
                        client,
                        f"/answers/{';'.join(answer_ids)}/comments",
                        {
                            "site": site,
                            "filter": "withbody",
                            "pagesize": 20,
                            **_key_param(),
                        },
                    )
                    for comment in answer_comments.get("items") or []:
                        items.append(_comment_mention(comment, site))
            next_page = int(state.get("page") or 1) + 1 if questions.get("has_more") else 1
            next_cursor = json.dumps(
                {
                    "page": next_page,
                    "fromdate": newest or None,
                    "site": site,
                }
            )
            return items, next_cursor


def _key_param() -> dict[str, str]:
    key = get_settings().stackexchange_key
    return {"key": key} if key else {}


def _parse_query(query: str) -> tuple[str, str]:
    text = (query or "").strip()
    default_site = get_settings().stackexchange_site or "stackoverflow"
    if text.lower().startswith("site:"):
        _, rest = text.split(":", 1)
        parts = rest.strip().split(None, 1)
        site = parts[0].strip() or default_site
        keyword = parts[1].strip() if len(parts) > 1 else ""
        return site, keyword
    return default_site, text


def _parse_cursor(cursor: str | None) -> dict[str, Any]:
    if not cursor:
        return {}
    try:
        payload = json.loads(cursor)
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _get(client: httpx.Client, path: str, params: dict[str, Any]) -> dict[str, Any]:
    response = client.get(f"{SE_API_BASE}{path}", params=params)
    payload = _safe_json(response)
    if payload.get("backoff"):
        time.sleep(int(payload["backoff"]))
    if payload.get("quota_remaining") == 0:
        raise StackExchangeQuotaError("Stack Exchange API quota exhausted")
    if response.status_code >= 400 or payload.get("error_id"):
        message = payload.get("error_message") or f"HTTP {response.status_code}"
        raise RuntimeError(f"Stack Exchange API error: {message}")
    return payload


def _safe_json(response: httpx.Response) -> dict[str, Any]:
    try:
        payload = response.json()
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _when(value: Any) -> str | None:
    if value is None:
        return None
    return datetime.fromtimestamp(int(value), tz=timezone.utc).isoformat()


def _owner(payload: dict[str, Any]) -> tuple[str | None, str | None]:
    owner = payload.get("owner") or {}
    name = owner.get("display_name")
    link = owner.get("link")
    return (str(name) if name else None, str(link) if link else None)


def _question_mention(question: dict[str, Any], site: str) -> MentionItem:
    title, title_media = html_to_text(question.get("title"))
    body, body_media = html_to_text(question.get("body"), base_url=question.get("link"))
    author, author_url = _owner(question)
    return {
        "external_id": f"se-{site}-q-{question['question_id']}",
        "source": "stackexchange",
        "item_type": "post",
        "author": author,
        "author_url": author_url,
        "body": " ".join(part for part in (title, body) if part),
        "published_at": _when(question.get("creation_date")),
        "url": question.get("link"),
        "media_links": title_media + body_media,
    }


def _answer_mention(answer: dict[str, Any], site: str) -> MentionItem:
    body, media = html_to_text(answer.get("body"), base_url=answer.get("link"))
    author, author_url = _owner(answer)
    link = answer.get("link") or (
        f"https://{site}.com/a/{answer['answer_id']}"
        if "." not in site
        else f"https://{site}/a/{answer['answer_id']}"
    )
    return {
        "external_id": f"se-{site}-a-{answer['answer_id']}",
        "source": "stackexchange",
        "item_type": "comment",
        "author": author,
        "author_url": author_url,
        "body": body,
        "published_at": _when(answer.get("creation_date")),
        "url": link,
        "media_links": media,
    }


def _comment_mention(comment: dict[str, Any], site: str) -> MentionItem:
    body, media = html_to_text(comment.get("body"), base_url=comment.get("link"))
    author, author_url = _owner(comment)
    post_id = comment.get("post_id")
    link = comment.get("link") or f"https://{site}/questions/{post_id}#comment{comment['comment_id']}"
    return {
        "external_id": f"se-{site}-c-{comment['comment_id']}",
        "source": "stackexchange",
        "item_type": "comment",
        "author": author,
        "author_url": author_url,
        "body": body,
        "published_at": _when(comment.get("creation_date")),
        "url": link,
        "media_links": media,
    }
