"""Theme providers. Real mention text is not sent to the Gemini free tier."""

from __future__ import annotations

from app.config import get_settings
from app.themes.base import ThemeHit, ThemeProvider
from app.themes.gemini import FAKE_SAMPLE_TEXTS, GeminiThemeProvider
from app.themes.mock import KeywordMockThemeProvider


def get_theme_provider(*, for_real_mention: bool = True) -> ThemeProvider:
    settings = get_settings()
    mode = settings.theme_provider.strip().lower() or "mock"
    if mode == "gemini" and settings.gemini_api_key.strip():
        if for_real_mention and settings.gemini_fake_data_only:
            return KeywordMockThemeProvider()
        return GeminiThemeProvider()
    return KeywordMockThemeProvider()


def extract_fake_theme_samples() -> list[dict[str, object]]:
    """Extract themes from canned fake texts. Used when Gemini must not see real data."""
    provider = get_theme_provider(for_real_mention=False)
    rows = []
    for text in FAKE_SAMPLE_TEXTS:
        rows.append({"text": text, "themes": provider.extract(text)})
    return rows


__all__ = [
    "FAKE_SAMPLE_TEXTS",
    "GeminiThemeProvider",
    "KeywordMockThemeProvider",
    "ThemeHit",
    "ThemeProvider",
    "extract_fake_theme_samples",
    "get_theme_provider",
]
