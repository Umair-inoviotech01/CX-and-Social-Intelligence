"""Extract video keyframes with ffmpeg and keep timestamps."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from app.config import get_settings


def resolve_ffmpeg() -> str:
    configured = get_settings().ffmpeg_path.strip()
    if configured:
        return configured
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg
    except ImportError as exc:
        raise RuntimeError("ffmpeg is required to extract video keyframes") from exc
    return imageio_ffmpeg.get_ffmpeg_exe()


def extract_keyframes(
    video_bytes: bytes,
    *,
    suffix: str = ".mp4",
    fps: float | None = None,
    max_frames: int | None = None,
) -> list[tuple[float, bytes]]:
    settings = get_settings()
    frame_rate = float(fps if fps is not None else settings.media_keyframe_fps)
    limit = int(max_frames if max_frames is not None else settings.media_max_keyframes)
    if frame_rate <= 0:
        raise RuntimeError("media_keyframe_fps must be greater than 0")
    if limit <= 0:
        raise RuntimeError("media_max_keyframes must be greater than 0")

    ffmpeg = resolve_ffmpeg()
    with tempfile.TemporaryDirectory(prefix="media-keyframes-") as tmp:
        tmp_dir = Path(tmp)
        video_path = tmp_dir / f"source{suffix}"
        video_path.write_bytes(video_bytes)
        pattern = tmp_dir / "frame_%04d.jpg"
        command = [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(video_path),
            "-vf",
            f"fps={frame_rate}",
            "-frames:v",
            str(limit),
            str(pattern),
        ]
        try:
            subprocess.run(command, check=True, capture_output=True, timeout=120)
        except FileNotFoundError as exc:
            raise RuntimeError("ffmpeg is required to extract video keyframes") from exc
        except subprocess.CalledProcessError as exc:
            detail = (exc.stderr or b"").decode("utf-8", errors="replace").strip()
            raise RuntimeError(detail or "ffmpeg could not extract keyframes") from exc
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("ffmpeg keyframe extraction timed out") from exc

        frames: list[tuple[float, bytes]] = []
        for index, frame_path in enumerate(sorted(tmp_dir.glob("frame_*.jpg"))):
            frames.append((round(index / frame_rate, 3), frame_path.read_bytes()))
        if not frames:
            raise RuntimeError("ffmpeg extracted no keyframes")
        return frames
