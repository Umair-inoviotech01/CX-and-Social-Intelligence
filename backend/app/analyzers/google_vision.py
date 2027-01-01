"""Google Cloud Vision adapter. Same Analyzer interface as the local detectors."""

from __future__ import annotations

from typing import Sequence

from app.analyzers.base import Finding, LogoReference


class GoogleVisionAnalyzer:
    provider = "google_vision"

    def detect_text(self, image: bytes) -> list[Finding]:
        raise RuntimeError("Google Cloud Vision is not configured")

    def detect_objects(self, image: bytes) -> list[Finding]:
        raise RuntimeError("Google Cloud Vision is not configured")

    def detect_logos(
        self,
        image: bytes,
        references: Sequence[LogoReference] | None = None,
    ) -> list[Finding]:
        raise RuntimeError("Google Cloud Vision is not configured")
