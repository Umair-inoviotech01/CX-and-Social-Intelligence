"""Logo detection by OpenCV ORB feature matching against uploaded references."""

from __future__ import annotations

from typing import Sequence

from app.analyzers.base import Finding, LogoReference
from app.analyzers.decode import decode_bgr

MIN_GOOD_MATCHES = 12
RATIO_TEST = 0.75


class OpenCvLogoAnalyzer:
    provider = "opencv"

    def detect_text(self, image: bytes) -> list[Finding]:
        return []

    def detect_objects(self, image: bytes) -> list[Finding]:
        return []

    def detect_logos(
        self,
        image: bytes,
        references: Sequence[LogoReference] | None = None,
    ) -> list[Finding]:
        import cv2
        import numpy as np

        if not references:
            return []

        scene = decode_bgr(image)
        scene_gray = cv2.cvtColor(scene, cv2.COLOR_BGR2GRAY)
        orb = cv2.ORB_create(1000)
        scene_kp, scene_des = orb.detectAndCompute(scene_gray, None)
        if scene_des is None or not scene_kp:
            return []

        matcher = cv2.BFMatcher(cv2.NORM_HAMMING)
        findings: list[Finding] = []
        for reference in references:
            try:
                logo = decode_bgr(reference["image_bytes"])
            except RuntimeError:
                continue
            logo_gray = cv2.cvtColor(logo, cv2.COLOR_BGR2GRAY)
            logo_kp, logo_des = orb.detectAndCompute(logo_gray, None)
            if logo_des is None or len(logo_kp) < 2:
                continue
            pairs = matcher.knnMatch(logo_des, scene_des, k=2)
            good = []
            for pair in pairs:
                if len(pair) < 2:
                    continue
                best, runner_up = pair
                if best.distance < RATIO_TEST * runner_up.distance:
                    good.append(best)
            if len(good) < MIN_GOOD_MATCHES:
                continue
            points = np.float32([scene_kp[match.trainIdx].pt for match in good])
            x_min, y_min = points.min(axis=0)
            x_max, y_max = points.max(axis=0)
            confidence = min(1.0, len(good) / max(len(logo_kp), 1))
            findings.append(
                {
                    "kind": "logo",
                    "text": reference["name"],
                    "confidence": round(float(confidence), 4),
                    "box": {
                        "x": float(x_min),
                        "y": float(y_min),
                        "w": float(max(x_max - x_min, 1.0)),
                        "h": float(max(y_max - y_min, 1.0)),
                    },
                    "provider": self.provider,
                }
            )
        return findings
