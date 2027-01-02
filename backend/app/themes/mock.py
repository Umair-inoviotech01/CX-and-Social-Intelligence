"""Keyword mock theme extraction for local work and the Gemini free tier."""

from __future__ import annotations

import re

from app.themes.base import ThemeHit

THEME_KEYWORDS: dict[str, tuple[str, ...]] = {
    "wait time": ("wait", "waiting", "queue", "slow", "slower"),
    "service": ("service", "staff", "support"),
    "pricing": ("price", "pricing", "cost", "expensive", "cheap"),
    "storage": ("storage", "usb", "drive", "disk"),
    "product": ("app", "application", "install", "software"),
    "demo": ("demo", "walkthrough"),
    "linux": ("linux",),
    "praise": ("great", "nice", "genius", "cool", "stars", "love", "awesome"),
    "problem": ("problem", "issue", "qualms", "bug"),
    "coffee": ("coffee", "espresso", "latte"),
    "refunds": ("refund", "refunds"),
}


def whole_word_match(text: str, keyword: str) -> bool:
    needle = (keyword or "").strip()
    if not needle:
        return False
    pattern = re.compile(r"(?<!\w)" + re.escape(needle) + r"(?!\w)", re.IGNORECASE)
    return pattern.search(text or "") is not None


class KeywordMockThemeProvider:
    provider = "mock"

    def extract(self, text: str) -> list[ThemeHit]:
        hits: list[ThemeHit] = []
        haystack = text or ""
        for name, keywords in THEME_KEYWORDS.items():
            matched = [keyword for keyword in keywords if whole_word_match(haystack, keyword)]
            if matched:
                hits.append(
                    {
                        "name": name,
                        "keywords": matched,
                        "provider": self.provider,
                    }
                )
        return hits
