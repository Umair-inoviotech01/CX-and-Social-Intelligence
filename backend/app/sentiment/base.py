"""Sentiment provider interface."""

from __future__ import annotations

from typing import Protocol, TypedDict


class SentimentResult(TypedDict):
    label: str
    score: float
    topic: str
    provider: str


class SentimentProvider(Protocol):
    provider: str

    def analyze(self, text: str) -> SentimentResult:
        """Return label, score, topic, and provider for one text."""
