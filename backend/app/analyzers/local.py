"""Local Analyzer that combines Tesseract OCR, YOLO objects, and OpenCV logos."""

from __future__ import annotations

from typing import Sequence

from app.analyzers.base import Finding, LogoReference
from app.analyzers.opencv_logo import OpenCvLogoAnalyzer
from app.analyzers.tesseract import TesseractAnalyzer
from app.analyzers.yolo import YoloAnalyzer


class LocalAnalyzer:
    provider = "local"

    def __init__(self) -> None:
        self._ocr = TesseractAnalyzer()
        self._objects = YoloAnalyzer()
        self._logos = OpenCvLogoAnalyzer()

    def detect_text(self, image: bytes) -> list[Finding]:
        return self._ocr.detect_text(image)

    def detect_objects(self, image: bytes) -> list[Finding]:
        return self._objects.detect_objects(image)

    def detect_logos(
        self,
        image: bytes,
        references: Sequence[LogoReference] | None = None,
    ) -> list[Finding]:
        return self._logos.detect_logos(image, references)
