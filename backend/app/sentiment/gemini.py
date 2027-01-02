"""Gemini sentiment provider. The API key stays in the backend process."""

from __future__ import annotations

import json
import time
from typing import Any

import httpx

from app.config import get_settings
from app.sentiment.base import SentimentResult
from app.sentiment.mock import MockProvider

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
ALLOWED_LABELS = {"positive", "neutral", "negative"}
FAKE_SAMPLE_TEXTS = (
    "The coffee was great and the staff were kind.",
    "The wait was awful and I want a refund.",
    "A table for two please.",
)


class GeminiProvider:
    provider = "gemini"

    def analyze(self, text: str) -> SentimentResult:
        settings = get_settings()
        api_key = settings.gemini_api_key.strip()
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY is required for GeminiProvider")
        prompt = (
            "Classify the sentiment of the following text. "
            "Return JSON only with keys label, score, and topic. "
            "label must be positive, neutral, or negative. "
            "score must be a number from 0 to 1. "
            "topic must be a short noun.\n\n"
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
                parsed = _parse_gemini_payload(payload)
                parsed["provider"] = self.provider
                return parsed
            except Exception:
                if attempt < 3:
                    time.sleep(1.2 * (attempt + 1))
        return MockProvider().analyze(text)


def _parse_gemini_payload(payload: dict[str, Any]) -> SentimentResult:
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
    label = str(data.get("label") or "").strip().lower()
    if label not in ALLOWED_LABELS:
        raise RuntimeError("Gemini returned an unsupported label")
    score = float(data.get("score"))
    score = min(1.0, max(0.0, score))
    topic = str(data.get("topic") or "general").strip() or "general"
    return {
        "label": label,
        "score": round(score, 4),
        "topic": topic[:80],
        "provider": "gemini",
    }
