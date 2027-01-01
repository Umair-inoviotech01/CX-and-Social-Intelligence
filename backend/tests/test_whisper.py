from app.analyzers.whisper import transcribe_media
from app.media_analysis import PipelineMediaAnalyzer
from tests.test_analyzers import FakeAnalyzer


class FakeSegment:
    def __init__(self, text, start, end, avg_logprob=-0.1):
        self.text = text
        self.start = start
        self.end = end
        self.avg_logprob = avg_logprob


def test_transcribe_media_keeps_segment_times(monkeypatch) -> None:
    class FakeModel:
        def transcribe(self, path, vad_filter=True):
            return (
                [
                    FakeSegment(" hello coffee ", 0.25, 1.5),
                    FakeSegment("  ", 1.5, 1.8),
                    FakeSegment("thanks", 1.8, 2.4, avg_logprob=-0.4),
                ],
                object(),
            )

    import numpy as np

    monkeypatch.setattr("app.analyzers.whisper._load_model", lambda: FakeModel())
    monkeypatch.setattr("app.analyzers.whisper._ensure_ffmpeg_on_path", lambda: None)
    monkeypatch.setattr(
        "app.analyzers.whisper._decode_audio",
        lambda path: np.ones(1600, dtype=np.float32),
    )
    findings = transcribe_media(b"audio-bytes", suffix=".wav")
    assert [item["text"] for item in findings] == ["hello coffee", "thanks"]
    assert findings[0]["kind"] == "transcript"
    assert findings[0]["start_sec"] == 0.25
    assert findings[0]["end_sec"] == 1.5
    assert findings[0]["provider"] == "faster-whisper"
    assert findings[0]["confidence"] is not None


def test_transcribe_media_skips_silent_files(monkeypatch) -> None:
    import numpy as np

    class FakeModel:
        def transcribe(self, path, vad_filter=True):
            raise AssertionError("silent media should not be transcribed")

    monkeypatch.setattr("app.analyzers.whisper._load_model", lambda: FakeModel())
    monkeypatch.setattr("app.analyzers.whisper._ensure_ffmpeg_on_path", lambda: None)
    monkeypatch.setattr(
        "app.analyzers.whisper._decode_audio",
        lambda path: np.zeros(0, dtype=np.float32),
    )
    assert transcribe_media(b"audio-bytes", suffix=".wav") == []


def test_pipeline_audio_returns_transcript_segments(monkeypatch) -> None:
    analyzer = PipelineMediaAnalyzer(FakeAnalyzer(), provider="local")
    monkeypatch.setattr(
        "app.media_analysis.download_media_object",
        lambda path: b"audio-bytes",
    )
    monkeypatch.setattr(
        "app.media_analysis.load_logo_references",
        lambda org_id: [],
    )
    monkeypatch.setattr(
        "app.media_analysis.transcribe_media",
        lambda payload, suffix=".wav": [
            {
                "kind": "transcript",
                "text": "table for two",
                "start_sec": 0.0,
                "end_sec": 1.2,
                "provider": "faster-whisper",
            }
        ],
    )
    findings = analyzer.analyze(
        {
            "org_id": 1,
            "type": "audio",
            "storage_path": "1/clip.wav",
        }
    )
    assert findings[0]["kind"] == "transcript"
    assert findings[0]["start_sec"] == 0.0
    assert findings[0]["end_sec"] == 1.2
