"""Theme provider interface."""

from __future__ import annotations

from typing import Protocol, TypedDict


class ThemeHit(TypedDict):
    name: str
    keywords: list[str]
    provider: str


class ThemeProvider(Protocol):
    provider: str

    def extract(self, text: str) -> list[ThemeHit]:
        """Return theme hits found in one text."""
