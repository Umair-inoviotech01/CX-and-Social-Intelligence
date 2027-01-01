"""Vision analyzer interface. Swap implementations without changing the pipeline."""

from __future__ import annotations

from typing import Protocol, Sequence, TypedDict, runtime_checkable


class Finding(TypedDict, total=False):
    kind: str
    text: str | None
    confidence: float | None
    box: dict[str, float] | None
    start_sec: float | None
    end_sec: float | None
    provider: str


class LogoReference(TypedDict):
    id: int
    name: str
    image_bytes: bytes


@runtime_checkable
class Analyzer(Protocol):
    """Still-image detectors. Google Cloud Vision can implement this later."""

    provider: str

    def detect_text(self, image: bytes) -> list[Finding]:
        """Return OCR findings for one image."""

    def detect_objects(self, image: bytes) -> list[Finding]:
        """Return object findings for one image."""

    def detect_logos(
        self,
        image: bytes,
        references: Sequence[LogoReference] | None = None,
    ) -> list[Finding]:
        """Return logo findings for one image."""
