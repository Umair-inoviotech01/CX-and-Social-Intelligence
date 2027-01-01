"""Decode uploaded image bytes for local vision libraries."""

from __future__ import annotations

import numpy as np


def decode_bgr(image: bytes):
    import cv2

    array = np.frombuffer(image, dtype=np.uint8)
    frame = cv2.imdecode(array, cv2.IMREAD_COLOR)
    if frame is None:
        raise RuntimeError("Could not decode image")
    return frame


def decode_rgb(image: bytes):
    import cv2

    return cv2.cvtColor(decode_bgr(image), cv2.COLOR_BGR2RGB)
