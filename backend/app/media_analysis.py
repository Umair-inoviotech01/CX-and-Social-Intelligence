"""Run one analysis job for a stored media asset."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol, Sequence

from psycopg.types.json import Jsonb

from app.analyzers import get_analyzer
from app.analyzers.base import Analyzer, LogoReference
from app.analyzers.keyframes import extract_keyframes
from app.analyzers.whisper import transcribe_media
from app.config import get_settings
from app.db import get_connection
from app.media_logos import load_logo_references
from app.org_scope import require_org_id
from app.storage import delete_media_object, download_media_object, upload_media_object


class MediaAnalyzer(Protocol):
    provider: str

    def analyze(self, asset: dict[str, Any]) -> list[dict[str, Any]]:
        """Return findings for one asset."""


class UnconfiguredMediaAnalyzer:
    provider = "unconfigured"

    def analyze(self, asset: dict[str, Any]) -> list[dict[str, Any]]:
        raise RuntimeError("Media analysis provider is not configured")


def analyze_still(
    analyzer: Analyzer,
    image: bytes,
    references: Sequence[LogoReference] | None = None,
    *,
    start_sec: float | None = None,
    end_sec: float | None = None,
) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    findings.extend(analyzer.detect_text(image))
    findings.extend(analyzer.detect_objects(image))
    findings.extend(analyzer.detect_logos(image, references))
    stamped: list[dict[str, Any]] = []
    for finding in findings:
        item = dict(finding)
        if start_sec is not None:
            item["start_sec"] = start_sec
        if end_sec is not None:
            item["end_sec"] = end_sec
        if not item.get("provider"):
            item["provider"] = analyzer.provider
        stamped.append(item)
    return stamped


class PipelineMediaAnalyzer:
    """Download an asset, run the Analyzer interface, and keep video timestamps."""

    def __init__(self, analyzer: Analyzer, provider: str | None = None) -> None:
        self._analyzer = analyzer
        self.provider = provider or analyzer.provider
        self.keyframes: list[tuple[float, bytes]] = []

    def analyze(self, asset: dict[str, Any]) -> list[dict[str, Any]]:
        org_id = require_org_id(None if asset.get("org_id") is None else str(asset.get("org_id")))
        media_type = str(asset.get("type") or "").strip().lower()
        storage_path = str(asset.get("storage_path") or "")
        if not storage_path:
            raise RuntimeError("storage_path is required")

        self.keyframes = []
        payload = download_media_object(path=storage_path)
        references = load_logo_references(org_id=org_id)
        suffix = Path(storage_path).suffix

        if media_type == "image":
            return analyze_still(self._analyzer, payload, references)
        if media_type == "video":
            findings = self._analyze_video(payload, references, storage_path)
            findings.extend(transcribe_media(payload, suffix=suffix or ".mp4"))
            return findings
        if media_type == "audio":
            return transcribe_media(payload, suffix=suffix or ".wav")
        raise RuntimeError("type must be image, video, or audio")

    def _analyze_video(
        self,
        payload: bytes,
        references: Sequence[LogoReference],
        storage_path: str,
    ) -> list[dict[str, Any]]:
        settings = get_settings()
        fps = float(settings.media_keyframe_fps)
        suffix = Path(storage_path).suffix or ".mp4"
        frames = extract_keyframes(payload, suffix=suffix)
        self.keyframes = frames
        findings: list[dict[str, Any]] = []
        frame_span = round(1.0 / fps, 3) if fps > 0 else 1.0
        for index, (start_sec, frame) in enumerate(frames):
            if index + 1 < len(frames):
                end_sec = frames[index + 1][0]
            else:
                end_sec = round(start_sec + frame_span, 3)
            findings.extend(
                analyze_still(
                    self._analyzer,
                    frame,
                    references,
                    start_sec=start_sec,
                    end_sec=end_sec,
                )
            )
        return findings


def get_media_analyzer() -> MediaAnalyzer:
    mode = get_settings().media_analyzer.strip().lower() or "local"
    if mode == "unconfigured":
        return UnconfiguredMediaAnalyzer()
    analyzer = get_analyzer()
    return PipelineMediaAnalyzer(analyzer, provider=analyzer.provider)


def analyze_media_asset(*, org_id: str, asset_id: int) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                select id, org_id, mention_id, type, storage_path, status
                from public.media_assets
                where id = %s
                  and org_id = %s
                """,
                (asset_id, scoped_org_id),
            )
            asset = cur.fetchone()
            if asset is None:
                raise RuntimeError("media asset not found for org_id")
            cur.execute(
                """
                update public.media_assets
                set status = 'processing',
                    error = null,
                    updated_at = now()
                where id = %s
                  and org_id = %s
                """,
                (asset_id, scoped_org_id),
            )
        conn.commit()

    analyzer = get_media_analyzer()
    try:
        findings = analyzer.analyze(dict(asset))
        _replace_keyframes(
            org_id=scoped_org_id,
            asset_id=asset_id,
            frames=getattr(analyzer, "keyframes", []) or [],
        )
    except Exception as exc:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    update public.media_assets
                    set status = 'failed',
                        error = %s,
                        updated_at = now()
                    where id = %s
                      and org_id = %s
                    """,
                    (str(exc), asset_id, scoped_org_id),
                )
            conn.commit()
        return {"id": asset_id, "status": "failed", "error": str(exc)}

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                delete from public.media_findings
                where asset_id = %s
                  and org_id = %s
                """,
                (asset_id, scoped_org_id),
            )
            for finding in findings:
                cur.execute(
                    """
                    insert into public.media_findings (
                        org_id, asset_id, kind, text, confidence, box,
                        start_sec, end_sec, provider
                    )
                    values (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        scoped_org_id,
                        asset_id,
                        finding.get("kind"),
                        finding.get("text"),
                        finding.get("confidence"),
                        Jsonb(finding["box"]) if finding.get("box") is not None else None,
                        finding.get("start_sec"),
                        finding.get("end_sec"),
                        finding.get("provider") or analyzer.provider,
                    ),
                )
            cur.execute(
                """
                update public.media_assets
                set status = 'ready',
                    error = null,
                    updated_at = now()
                where id = %s
                  and org_id = %s
                """,
                (asset_id, scoped_org_id),
            )
        conn.commit()
    from app.listening import refresh_org_query_matches

    refresh_org_query_matches(org_id=scoped_org_id)
    return {"id": asset_id, "status": "ready", "findings": len(findings)}


def _replace_keyframes(
    *,
    org_id: str,
    asset_id: int,
    frames: list[tuple[float, bytes]],
) -> None:
    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                select storage_path
                from public.media_keyframes
                where asset_id = %s
                  and org_id = %s
                """,
                (asset_id, scoped_org_id),
            )
            old_paths = [str(row["storage_path"]) for row in cur.fetchall()]
            cur.execute(
                """
                delete from public.media_keyframes
                where asset_id = %s
                  and org_id = %s
                """,
                (asset_id, scoped_org_id),
            )
        conn.commit()

    for path in old_paths:
        delete_media_object(path=path)

    stored: list[tuple[float, str]] = []
    for index, (start_sec, frame) in enumerate(frames):
        storage_path = f"{scoped_org_id}/keyframes/{asset_id}/{index:04d}.jpg"
        upload_media_object(path=storage_path, data=frame, content_type="image/jpeg")
        stored.append((float(start_sec), storage_path))

    if not stored:
        return

    with get_connection() as conn:
        with conn.cursor() as cur:
            for start_sec, storage_path in stored:
                cur.execute(
                    """
                    insert into public.media_keyframes (
                        org_id, asset_id, start_sec, storage_path
                    )
                    values (%s, %s, %s, %s)
                    """,
                    (scoped_org_id, asset_id, start_sec, storage_path),
                )
        conn.commit()
