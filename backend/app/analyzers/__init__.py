from app.analyzers.base import Analyzer, Finding, LogoReference
from app.analyzers.google_vision import GoogleVisionAnalyzer
from app.analyzers.local import LocalAnalyzer

__all__ = [
    "Analyzer",
    "Finding",
    "GoogleVisionAnalyzer",
    "LocalAnalyzer",
    "LogoReference",
]


def get_analyzer() -> Analyzer:
    from app.config import get_settings

    mode = get_settings().media_analyzer.strip().lower() or "local"
    if mode == "google":
        return GoogleVisionAnalyzer()
    if mode == "unconfigured":
        raise RuntimeError("Media analysis provider is not configured")
    return LocalAnalyzer()
