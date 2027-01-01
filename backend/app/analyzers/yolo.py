"""Object detection with Ultralytics YOLO. Ultralytics is AGPL-3.0 licensed."""

from __future__ import annotations

from typing import Any

from app.analyzers.base import Finding
from app.analyzers.decode import decode_bgr
from app.config import get_settings

_MODEL: Any = None


def _load_model():
    global _MODEL
    if _MODEL is None:
        from ultralytics import YOLO

        _MODEL = YOLO(get_settings().yolo_model)
    return _MODEL


class YoloAnalyzer:
    provider = "ultralytics"

    def detect_text(self, image: bytes) -> list[Finding]:
        return []

    def detect_objects(self, image: bytes) -> list[Finding]:
        frame = decode_bgr(image)
        results = _load_model().predict(frame, verbose=False)
        findings: list[Finding] = []
        for result in results:
            names = result.names or {}
            boxes = getattr(result, "boxes", None)
            if boxes is None:
                continue
            for box in boxes:
                xyxy = box.xyxy[0].tolist()
                class_id = int(box.cls[0])
                confidence = float(box.conf[0])
                findings.append(
                    {
                        "kind": "object",
                        "text": str(names.get(class_id, class_id)),
                        "confidence": round(confidence, 4),
                        "box": {
                            "x": float(xyxy[0]),
                            "y": float(xyxy[1]),
                            "w": float(xyxy[2] - xyxy[0]),
                            "h": float(xyxy[3] - xyxy[1]),
                        },
                        "provider": self.provider,
                    }
                )
        return findings

    def detect_logos(self, image: bytes, references=None) -> list[Finding]:
        return []
