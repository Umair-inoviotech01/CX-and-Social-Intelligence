"""Deterministic fake sentiment for local work and the Gemini free tier."""

from __future__ import annotations

from app.sentiment.base import SentimentResult

POSITIVE = {"good", "great", "love", "best", "happy", "excellent", "nice", "thanks"}
NEGATIVE = {"bad", "worst", "hate", "awful", "poor", "angry", "refund", "slow"}
TOPICS = {
    "coffee": "coffee",
    "shop": "store",
    "table": "service",
    "service": "service",
    "price": "pricing",
    "staff": "staff",
    "wait": "service",
}


class MockProvider:
    provider = "mock"

    def analyze(self, text: str) -> SentimentResult:
        words = [part.strip(".,!?").lower() for part in (text or "").split() if part.strip()]
        positive = sum(1 for word in words if word in POSITIVE)
        negative = sum(1 for word in words if word in NEGATIVE)
        if positive > negative:
            label = "positive"
            score = min(0.99, 0.6 + 0.1 * positive)
        elif negative > positive:
            label = "negative"
            score = min(0.99, 0.6 + 0.1 * negative)
        else:
            label = "neutral"
            score = 0.5
        topic = "general"
        for word in words:
            if word in TOPICS:
                topic = TOPICS[word]
                break
        return {
            "label": label,
            "score": round(float(score), 4),
            "topic": topic,
            "provider": self.provider,
        }
