"""OCR analyzer backed by Tesseract through pytesseract."""

from __future__ import annotations

import os
from pathlib import Path

from app.analyzers.base import Finding
from app.analyzers.decode import decode_rgb
from app.config import get_settings

WINDOWS_TESSERACT = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")


def _configure_tesseract() -> None:
    import pytesseract

    configured = get_settings().tesseract_cmd.strip()
    if configured:
        pytesseract.pytesseract.tesseract_cmd = configured
        return
    if os.name == "nt" and WINDOWS_TESSERACT.is_file():
        pytesseract.pytesseract.tesseract_cmd = str(WINDOWS_TESSERACT)


class TesseractAnalyzer:
    provider = "tesseract"

    def detect_text(self, image: bytes) -> list[Finding]:
        import pytesseract
        from pytesseract import Output

        _configure_tesseract()
        rgb = decode_rgb(image)
        data = pytesseract.image_to_data(rgb, output_type=Output.DICT)
        findings: list[Finding] = []
        count = len(data.get("text") or [])
        for index in range(count):
            text = str(data["text"][index] or "").strip()
            if not text:
                continue
            try:
                confidence = float(data["conf"][index])
            except (TypeError, ValueError):
                confidence = -1
            if confidence < 0:
                continue
            findings.append(
                {
                    "kind": "ocr",
                    "text": text,
                    "confidence": round(confidence / 100.0, 4),
                    "box": {
                        "x": float(data["left"][index]),
                        "y": float(data["top"][index]),
                        "w": float(data["width"][index]),
                        "h": float(data["height"][index]),
                    },
                    "provider": self.provider,
                }
            )
        return findings

    def detect_objects(self, image: bytes) -> list[Finding]:
        return []

    def detect_logos(self, image: bytes, references=None) -> list[Finding]:
        return []
