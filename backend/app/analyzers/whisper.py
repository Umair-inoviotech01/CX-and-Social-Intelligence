"""Transcribe audio and video audio with faster-whisper."""

from __future__ import annotations

import math
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import numpy as np

from app.analyzers.base import Finding
from app.analyzers.keyframes import resolve_ffmpeg
from app.config import get_settings

_MODEL: Any = None


def _ensure_ffmpeg_on_path() -> None:
    ffmpeg = resolve_ffmpeg()
    folder = str(Path(ffmpeg).resolve().parent)
    current = os.environ.get("PATH", "")
    if folder.lower() not in current.lower():
        os.environ["PATH"] = folder + os.pathsep + current


def _load_model():
    global _MODEL
    if _MODEL is None:
        from faster_whisper import WhisperModel

        settings = get_settings()
        _MODEL = WhisperModel(
            settings.whisper_model,
            device=settings.whisper_device,
            compute_type=settings.whisper_compute_type,
        )
    return _MODEL


def _decode_audio(media_path: Path) -> np.ndarray:
    """Decode any audio/video file to 16 kHz mono float32 samples with ffmpeg.

    faster-whisper 1.2.1 still calls PyAV with metadata_errors, which PyAV 19
    removed. Decoding here keeps transcription working on current installs.
    """
    ffmpeg = resolve_ffmpeg()
    command = [
        ffmpeg,
        "-nostdin",
        "-i",
        str(media_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-f",
        "s16le",
        "-acodec",
        "pcm_s16le",
        "pipe:1",
    ]
    result = subprocess.run(command, capture_output=True, check=False)
    if result.returncode != 0:
        stderr = result.stderr.decode("utf-8", errors="ignore")
        if "does not contain any stream" in stderr or "matches no streams" in stderr:
            return np.zeros(0, dtype=np.float32)
        raise RuntimeError(f"ffmpeg could not decode audio: {stderr[-400:]}")
    if not result.stdout:
        return np.zeros(0, dtype=np.float32)
    return np.frombuffer(result.stdout, dtype=np.int16).astype(np.float32) / 32768.0


def _confidence(avg_logprob: float | None) -> float | None:
    if avg_logprob is None:
        return None
    try:
        return round(min(1.0, max(0.0, math.exp(float(avg_logprob)))), 4)
    except (TypeError, ValueError, OverflowError):
        return None


def transcribe_media(payload: bytes, *, suffix: str = ".wav") -> list[Finding]:
    if not payload:
        raise RuntimeError("Media file is empty")

    _ensure_ffmpeg_on_path()
    model = _load_model()
    with tempfile.TemporaryDirectory(prefix="media-whisper-") as tmp:
        media_path = Path(tmp) / f"source{suffix or '.wav'}"
        media_path.write_bytes(payload)
        try:
            audio = _decode_audio(media_path)
            if audio.size == 0:
                return []
            segments, _info = model.transcribe(audio, vad_filter=True)
        except Exception as exc:
            raise RuntimeError(f"faster-whisper could not transcribe media: {exc}") from exc

        findings: list[Finding] = []
        for segment in segments:
            text = str(getattr(segment, "text", "") or "").strip()
            if not text:
                continue
            findings.append(
                {
                    "kind": "transcript",
                    "text": text,
                    "confidence": _confidence(getattr(segment, "avg_logprob", None)),
                    "box": None,
                    "start_sec": round(float(segment.start), 3),
                    "end_sec": round(float(segment.end), 3),
                    "provider": "faster-whisper",
                }
            )
        return findings
