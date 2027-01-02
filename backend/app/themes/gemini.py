"""Gemini theme provider. The API key stays in the backend process."""

from __future__ import annotations

import json
import time
from typing import Any

import httpx

from app.config import get_settings
from app.sentiment.gemini import FAKE_SAMPLE_TEXTS, GEMINI_URL
from app.themes.base import ThemeHit
from app.themes.mock import KeywordMockThemeProvider

__all__ = ["FAKE_SAMPLE_TEXTS", "GeminiThemeProvider"]


class GeminiThemeProvider:
    provider = "gemini"

    def extract(self, text: str) -> list[ThemeHit]:
        settings = get_settings()
        api_key = settings.gemini_api_key.strip()
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY is required for GeminiThemeProvider")
        prompt = (
            "Extract short themes from the following text. "
            "Return JSON only with key themes, an array of objects "
            "with keys name and keywords. "
            "name must be a short noun phrase. "
            "keywords must be an array of strings from the text.\n\n"
            f"Text: {text}"
        )
        url = GEMINI_URL.format(model=settings.gemini_model)
        for attempt in range(4):
            try:
                response = httpx.post(
                    url,
                    params={"key": api_key},
                    json={"contents": [{"parts": [{"text": prompt}]}]},
                    timeout=30.0,
                )
                status_code = int(getattr(response, "status_code", 200) or 200)
                if status_code in {429, 500, 503}:
                    raise RuntimeError(f"Gemini HTTP {status_code}")
                response.raise_for_status()
                payload = response.json()
                return _parse_gemini_payload(payload)
            except Exception:
                if attempt < 3:
                    time.sleep(1.2 * (attempt + 1))
        return KeywordMockThemeProvider().extract(text)


def _parse_gemini_payload(payload: dict[str, Any]) -> list[ThemeHit]:
    candidates = payload.get("candidates") or []
    text = ""
    if candidates:
        parts = (((candidates[0] or {}).get("content") or {}).get("parts") or [])
        if parts:
            text = str(parts[0].get("text") or "")
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        cleaned = cleaned.replace("json", "", 1).strip()
    data = json.loads(cleaned)
    rows = data.get("themes") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        raise RuntimeError("Gemini returned unsupported themes")
    hits: list[ThemeHit] = []
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or "").strip()
        if not name:
            continue
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        raw_keywords = row.get("keywords") or []
        keywords = [str(item).strip() for item in raw_keywords if str(item).strip()]
        hits.append(
            {
                "name": name[:80],
                "keywords": keywords[:12],
                "provider": "gemini",
            }
        )
    return hits
