from io import BytesIO
from pathlib import Path

import pytest

from app.analyzers.base import Analyzer
from app.analyzers.google_vision import GoogleVisionAnalyzer
from app.analyzers.local import LocalAnalyzer
from app.analyzers.opencv_logo import OpenCvLogoAnalyzer
from app.media_analysis import PipelineMediaAnalyzer, analyze_still


def _png_with_text(text: str) -> bytes:
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGB", (480, 160), "white")
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("arial.ttf", 48)
    except OSError:
        font = ImageFont.load_default()
    draw.text((24, 48), text, fill="black", font=font)
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _pattern_png(seed: int = 1) -> bytes:
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (240, 240), "white")
    draw = ImageDraw.Draw(image)
    draw.rectangle((16, 16, 224, 224), outline="black", width=8)
    draw.ellipse((48, 48, 192, 192), outline="black", width=8)
    draw.polygon([(120, 36), (204, 120), (120, 204), (36, 120)], outline="black")
    for offset in range(0, 200, 18):
        draw.line((20, offset + 20, 220, 220 - offset), fill="black", width=2)
        draw.rectangle((30 + offset // 4, 30, 42 + offset // 4, 54), fill="black")
    if seed:
        draw.rectangle((96, 96, 144, 144), fill="black")
        draw.text((78, 108), "NS", fill="white")
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


class FakeAnalyzer:
    provider = "fake"

    def detect_text(self, image: bytes):
        return [{"kind": "ocr", "text": "hello", "confidence": 0.9, "provider": "fake"}]

    def detect_objects(self, image: bytes):
        return [{"kind": "object", "text": "cup", "confidence": 0.8, "provider": "fake"}]

    def detect_logos(self, image: bytes, references=None):
        name = references[0]["name"] if references else "none"
        return [{"kind": "logo", "text": name, "confidence": 0.7, "provider": "fake"}]


def test_local_and_google_implement_analyzer_interface() -> None:
    assert isinstance(LocalAnalyzer(), Analyzer)
    assert isinstance(GoogleVisionAnalyzer(), Analyzer)
    assert isinstance(FakeAnalyzer(), Analyzer)


def test_google_vision_is_a_replaceable_stub() -> None:
    analyzer = GoogleVisionAnalyzer()
    with pytest.raises(RuntimeError, match="not configured"):
        analyzer.detect_text(b"image")
    with pytest.raises(RuntimeError, match="not configured"):
        analyzer.detect_objects(b"image")
    with pytest.raises(RuntimeError, match="not configured"):
        analyzer.detect_logos(b"image", [])


def test_analyze_still_runs_all_detectors_and_keeps_timestamps() -> None:
    findings = analyze_still(
        FakeAnalyzer(),
        b"frame",
        [{"id": 1, "name": "Northstar", "image_bytes": b"logo"}],
        start_sec=2.0,
        end_sec=3.0,
    )
    assert [item["kind"] for item in findings] == ["ocr", "object", "logo"]
    assert all(item["start_sec"] == 2.0 and item["end_sec"] == 3.0 for item in findings)
    assert findings[2]["text"] == "Northstar"


def test_tesseract_reads_text_from_image() -> None:
    pytest.importorskip("pytesseract")
    pytest.importorskip("PIL")
    from app.analyzers.tesseract import TesseractAnalyzer

    findings = TesseractAnalyzer().detect_text(_png_with_text("COFFEE"))
    texts = " ".join(item["text"] or "" for item in findings).upper()
    assert "COFFEE" in texts
    assert all(item["kind"] == "ocr" for item in findings)
    assert all(item["provider"] == "tesseract" for item in findings)


def test_opencv_matches_uploaded_reference_logo() -> None:
    pytest.importorskip("cv2")
    logo = _pattern_png()
    scene = _pattern_png()
    findings = OpenCvLogoAnalyzer().detect_logos(
        scene,
        [{"id": 4, "name": "Northstar", "image_bytes": logo}],
    )
    assert findings
    assert findings[0]["kind"] == "logo"
    assert findings[0]["text"] == "Northstar"
    assert findings[0]["provider"] == "opencv"
    assert findings[0]["box"]["w"] > 0


def test_opencv_returns_no_logo_without_references() -> None:
    pytest.importorskip("cv2")
    assert OpenCvLogoAnalyzer().detect_logos(_pattern_png(), []) == []


def test_pipeline_video_keeps_keyframe_timestamps(monkeypatch) -> None:
    analyzer = PipelineMediaAnalyzer(FakeAnalyzer(), provider="local")
    monkeypatch.setattr(
        "app.media_analysis.download_media_object",
        lambda path: b"video-bytes",
    )
    monkeypatch.setattr(
        "app.media_analysis.load_logo_references",
        lambda org_id: [{"id": 1, "name": "Northstar", "image_bytes": b"logo"}],
    )
    monkeypatch.setattr(
        "app.media_analysis.extract_keyframes",
        lambda payload, suffix=".mp4": [(0.0, b"frame-a"), (1.0, b"frame-b")],
    )
    monkeypatch.setattr(
        "app.media_analysis.transcribe_media",
        lambda payload, suffix=".mp4": [
            {
                "kind": "transcript",
                "text": "hello coffee",
                "confidence": 0.91,
                "start_sec": 0.2,
                "end_sec": 1.4,
                "provider": "faster-whisper",
            }
        ],
    )
    findings = analyzer.analyze(
        {
            "org_id": 1,
            "type": "video",
            "storage_path": "1/clip.mp4",
        }
    )
    starts = sorted({item["start_sec"] for item in findings if item["kind"] != "transcript"})
    assert starts == [0.0, 1.0]
    assert {item["kind"] for item in findings} == {"ocr", "object", "logo", "transcript"}
    assert analyzer.keyframes == [(0.0, b"frame-a"), (1.0, b"frame-b")]


def test_extract_keyframes_uses_ffmpeg(monkeypatch, tmp_path: Path) -> None:
    from app.analyzers import keyframes

    captured = {}

    def fake_run(command, check, capture_output, timeout):
        captured["command"] = command
        frame = Path(command[-1].replace("%04d", "0001"))
        frame.write_bytes(b"jpeg-frame")

        class Result:
            returncode = 0

        return Result()

    monkeypatch.setattr(keyframes, "resolve_ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(keyframes.subprocess, "run", fake_run)
    frames = keyframes.extract_keyframes(b"video", suffix=".mp4", fps=1, max_frames=5)
    assert frames == [(0.0, b"jpeg-frame")]
    assert captured["command"][0] == "ffmpeg"
    assert any(str(part).startswith("fps=") for part in captured["command"])
