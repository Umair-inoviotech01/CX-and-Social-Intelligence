"""Sentiment providers. Real mention text is not sent to the Gemini free tier."""

from __future__ import annotations

from app.config import get_settings
from app.sentiment.base import SentimentProvider, SentimentResult
from app.sentiment.gemini import FAKE_SAMPLE_TEXTS, GeminiProvider
from app.sentiment.mock import MockProvider


def get_sentiment_provider(*, for_real_mention: bool = True) -> SentimentProvider:
    settings = get_settings()
    mode = settings.sentiment_provider.strip().lower() or "mock"
    if mode == "gemini" and settings.gemini_api_key.strip():
        if for_real_mention and settings.gemini_fake_data_only:
            return MockProvider()
        return GeminiProvider()
    return MockProvider()


def score_fake_samples() -> list[dict[str, str | float]]:
    """Score canned fake texts. Used when Gemini free-tier must not see real data."""
    provider = get_sentiment_provider(for_real_mention=False)
    rows = []
    for text in FAKE_SAMPLE_TEXTS:
        result = provider.analyze(text)
        rows.append({"text": text, **result})
    return rows


__all__ = [
    "FAKE_SAMPLE_TEXTS",
    "GeminiProvider",
    "MockProvider",
    "SentimentProvider",
    "SentimentResult",
    "get_sentiment_provider",
    "score_fake_samples",
]
