"""Org-scoped cohort comparison for volume, share of voice, sentiment, and themes."""

from __future__ import annotations

import csv
import io
from datetime import date, datetime
from typing import Any

from fastapi import HTTPException

from app.config import get_settings
from app.db import get_connection
from app.mentions import ALLOWED_SOURCES
from app.org_scope import require_org_id
from app.sentiment_store import score_missing_mentions

TAG_KINDS = {"brand", "competitor", "product", "location"}
ALLOWED_KINDS = TAG_KINDS | {"source", "date_range"}
COMPARE_TABS = ("competitive", "consumer", "product", "location")
MIN_COHORTS = 2
MAX_COHORTS = 4
SAMPLE_SIZE_WARN = 30
TOP_THEME_LIMIT = 5
SOURCE_MENTION_LIMIT = 8
SOV_FORMULA = "cohort volume / sum of compared cohort volumes"
CSV_COLUMNS = (
    "row_type",
    "cohort",
    "kind",
    "volume",
    "sample_size",
    "share_of_voice",
    "positive",
    "neutral",
    "negative",
    "positive_share",
    "neutral_share",
    "negative_share",
    "top_themes",
    "warnings",
    "mention_id",
    "mention_source",
    "mention_url",
    "mention_body",
    "sample",
    "mock_sentiment",
)
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r", "\n")


def _parse_date(value: str | None, field_name: str) -> date | None:
    if value is None or not str(value).strip():
        return None
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"{field_name} must be an ISO date (YYYY-MM-DD)",
        ) from exc


def _share(part: int, total: int) -> float:
    if total <= 0:
        return 0.0
    return round(part / total, 4)


def csv_safe_cell(value: Any) -> str:
    text = "" if value is None else str(value)
    stripped = text.lstrip(" ")
    if text[:1] in FORMULA_PREFIXES or stripped[:1] in {"=", "+", "-", "@"}:
        return "'" + text
    return text


def _is_sample_name(value: str | None) -> bool:
    return str(value or "").startswith("Sample ")


def _mock_sentiment_default() -> bool:
    settings = get_settings()
    mode = (settings.sentiment_provider or "mock").strip().lower() or "mock"
    if mode == "mock":
        return True
    return bool(settings.gemini_fake_data_only)


def _clean_kind(value: str) -> str:
    cleaned = (value or "").strip().lower()
    if cleaned not in ALLOWED_KINDS:
        raise HTTPException(
            status_code=400,
            detail="kind must be brand, competitor, product, location, source, or date_range",
        )
    return cleaned


def list_cohort_options(*, org_id: str) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                select id, name, type
                from public.tags
                where org_id = %s
                  and type in ('brand', 'competitor', 'product', 'location')
                order by type, name, id
                """,
                (scoped_org_id,),
            )
            tags = [dict(row) for row in cur.fetchall()]
            cur.execute(
                """
                select distinct type
                from public.sources
                where org_id = %s
                order by type
                """,
                (scoped_org_id,),
            )
            sources = [str(row["type"]) for row in cur.fetchall()]
    grouped: dict[str, list[dict[str, Any]]] = {kind: [] for kind in sorted(TAG_KINDS)}
    for tag in tags:
        grouped.setdefault(str(tag["type"]), []).append(
            {"id": int(tag["id"]), "name": tag["name"], "type": tag["type"]}
        )
    return {
        "org_id": scoped_org_id,
        "kinds": sorted(ALLOWED_KINDS),
        "tags": grouped,
        "sources": sources,
        "tabs": list(COMPARE_TABS),
        "sample": any(_is_sample_name(tag.get("name")) for tag in tags),
        "mock_sentiment": _mock_sentiment_default(),
        "sample_size_warn_below": SAMPLE_SIZE_WARN,
    }


def _require_tag(cur: Any, *, org_id: str, tag_id: int, kind: str) -> dict[str, Any]:
    cur.execute(
        """
        select id, name, type
        from public.tags
        where id = %s
          and org_id = %s
        """,
        (tag_id, org_id),
    )
    row = cur.fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Tag not found")
    if str(row["type"]) != kind:
        raise HTTPException(status_code=400, detail=f"tag is not a {kind} tag")
    return dict(row)


def _normalize_cohort(cur: Any, *, org_id: str, raw: dict[str, Any], index: int) -> dict[str, Any]:
    kind = _clean_kind(str(raw.get("kind") or ""))
    label = str(raw.get("label") or "").strip()
    spec: dict[str, Any] = {"kind": kind, "index": index}
    start = _parse_date(raw.get("from") or raw.get("date_from"), "from")
    end = _parse_date(raw.get("to") or raw.get("date_to"), "to")
    if start is not None and end is not None and start > end:
        raise HTTPException(status_code=400, detail="from must be on or before to")
    spec["from"] = start.isoformat() if start else None
    spec["to"] = end.isoformat() if end else None
    if kind in TAG_KINDS:
        tag_id = raw.get("tag_id")
        if tag_id is None or str(tag_id).strip() == "":
            raise HTTPException(status_code=400, detail=f"{kind} cohort requires tag_id")
        tag = _require_tag(cur, org_id=org_id, tag_id=int(tag_id), kind=kind)
        spec["tag_id"] = int(tag["id"])
        spec["label"] = label or str(tag["name"])
        spec["sample"] = _is_sample_name(tag.get("name"))
        return spec
    if kind == "source":
        source = str(raw.get("source") or "").strip().lower()
        if source not in ALLOWED_SOURCES:
            raise HTTPException(status_code=400, detail="unsupported source cohort")
        spec["source"] = source
        spec["label"] = label or source
        spec["sample"] = False
        return spec
    if start is None and end is None:
        raise HTTPException(status_code=400, detail="date_range cohort requires from or to")
    spec["sample"] = False
    if label:
        spec["label"] = label
    elif start and end:
        spec["label"] = f"{start.isoformat()} to {end.isoformat()}"
    elif start:
        spec["label"] = f"from {start.isoformat()}"
    else:
        spec["label"] = f"to {end.isoformat()}"
    return spec


def _cohort_filters(spec: dict[str, Any], *, org_id: str) -> tuple[list[str], list[Any]]:
    filters = ["m.org_id = %s"]
    params: list[Any] = [org_id]
    kind = spec["kind"]
    if kind in TAG_KINDS:
        filters.append(
            """
            exists (
              select 1
              from public.mention_tags mt
              join public.tags t
                on t.id = mt.tag_id
               and t.org_id = mt.org_id
              where mt.org_id = m.org_id
                and mt.mention_id = m.id
                and mt.tag_id = %s
                and mt.removed = false
                and t.type = %s
            )
            """
        )
        params.extend([spec["tag_id"], kind])
    elif kind == "source":
        filters.append("s.type = %s")
        params.append(spec["source"])
    start = spec.get("from")
    end = spec.get("to")
    if start:
        filters.append("m.published_at >= %s")
        params.append(datetime.combine(date.fromisoformat(start), datetime.min.time()))
    if end:
        filters.append("m.published_at < (%s::date + interval '1 day')")
        params.append(end)
    return filters, params


def _cohort_metrics(cur: Any, *, org_id: str, spec: dict[str, Any]) -> dict[str, Any]:
    filters, params = _cohort_filters(spec, org_id=org_id)
    where_sql = " and ".join(filters)
    from_sql = """
        from public.mentions m
        join public.sources s
          on s.id = m.source_id
         and s.org_id = m.org_id
    """
    cur.execute(
        f"""
        select
          count(*) as volume,
          count(*) filter (where m.sentiment_label = 'positive') as positive,
          count(*) filter (where m.sentiment_label = 'neutral') as neutral,
          count(*) filter (where m.sentiment_label = 'negative') as negative
        {from_sql}
        where {where_sql}
        """,
        params,
    )
    row = dict(cur.fetchone() or {})
    volume = int(row.get("volume") or 0)
    positive = int(row.get("positive") or 0)
    neutral = int(row.get("neutral") or 0)
    negative = int(row.get("negative") or 0)
    scored = positive + neutral + negative
    cur.execute(
        f"""
        select th.id, th.name, count(*) as mention_count
        {from_sql}
        join public.mention_themes mt
          on mt.mention_id = m.id
         and mt.org_id = m.org_id
        join public.themes th
          on th.id = mt.theme_id
         and th.org_id = mt.org_id
        where {where_sql}
          and th.merged_into_id is null
        group by th.id, th.name
        order by count(*) desc, th.name, th.id
        limit %s
        """,
        [*params, TOP_THEME_LIMIT],
    )
    top_themes = [
        {
            "id": int(item["id"]),
            "name": item["name"],
            "mention_count": int(item["mention_count"] or 0),
        }
        for item in cur.fetchall()
    ]
    cur.execute(
        f"""
        select m.id, m.body, m.url, m.author, m.published_at, m.sentiment_label,
               m.sentiment_provider, s.type as source
        {from_sql}
        where {where_sql}
        order by m.published_at desc nulls last, m.id desc
        limit %s
        """,
        [*params, SOURCE_MENTION_LIMIT],
    )
    source_mentions = []
    providers: set[str] = set()
    for item in cur.fetchall():
        provider = str(item.get("sentiment_provider") or "").strip()
        if provider:
            providers.add(provider)
        source_mentions.append(
            {
                "id": int(item["id"]),
                "body": item.get("body"),
                "url": item.get("url"),
                "author": item.get("author"),
                "published_at": item.get("published_at"),
                "sentiment_label": item.get("sentiment_label"),
                "sentiment_provider": item.get("sentiment_provider"),
                "source": item.get("source"),
            }
        )
    warnings: list[str] = []
    empty = volume == 0
    if empty:
        warnings.append("No mentions in this cohort.")
    elif volume < SAMPLE_SIZE_WARN:
        warnings.append(f"Sample size is {volume}, below {SAMPLE_SIZE_WARN}.")
    payload = {
        "kind": spec["kind"],
        "label": spec["label"],
        "volume": volume,
        "sample_size": volume,
        "positive": positive,
        "neutral": neutral,
        "negative": negative,
        "scored": scored,
        "positive_share": _share(positive, scored),
        "neutral_share": _share(neutral, scored),
        "negative_share": _share(negative, scored),
        "top_themes": top_themes,
        "source_mentions": source_mentions,
        "sentiment_providers": sorted(providers),
        "empty": empty,
        "low_sample": (not empty) and volume < SAMPLE_SIZE_WARN,
        "warnings": warnings,
        "sample": bool(spec.get("sample")),
        "mentions_filter": {
            "tag_id": spec.get("tag_id"),
            "source": spec.get("source"),
            "from": spec.get("from"),
            "to": spec.get("to"),
        },
    }
    if spec["kind"] in TAG_KINDS:
        payload["tag_id"] = spec["tag_id"]
    elif spec["kind"] == "source":
        payload["source"] = spec["source"]
    if spec["kind"] == "date_range" or spec.get("from") or spec.get("to"):
        payload["from"] = spec.get("from")
        payload["to"] = spec.get("to")
    return payload


def compare_cohorts(*, org_id: str, cohorts: list[dict[str, Any]]) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    if not isinstance(cohorts, list):
        raise HTTPException(status_code=400, detail="cohorts must be a list")
    if len(cohorts) < MIN_COHORTS or len(cohorts) > MAX_COHORTS:
        raise HTTPException(status_code=400, detail="compare 2 to 4 cohorts")
    score_missing_mentions(org_id=scoped_org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            specs = [
                _normalize_cohort(cur, org_id=scoped_org_id, raw=dict(item or {}), index=index)
                for index, item in enumerate(cohorts)
            ]
            rows = [
                _cohort_metrics(cur, org_id=scoped_org_id, spec=spec)
                for spec in specs
            ]
    compared_volume = sum(int(row["volume"]) for row in rows)
    for row in rows:
        row["share_of_voice"] = _share(int(row["volume"]), compared_volume)
    warnings = []
    if compared_volume == 0:
        warnings.append("No mentions matched the selected cohorts.")
    if any(row["low_sample"] for row in rows):
        warnings.append(f"One or more cohorts have a sample size below {SAMPLE_SIZE_WARN}.")
    providers = sorted(
        {
            provider
            for row in rows
            for provider in (row.get("sentiment_providers") or [])
        }
    )
    mock_sentiment = _mock_sentiment_default() or "mock" in providers
    return {
        "org_id": scoped_org_id,
        "compared_volume": compared_volume,
        "share_of_voice_formula": SOV_FORMULA,
        "sample_size_warn_below": SAMPLE_SIZE_WARN,
        "cohorts": rows,
        "warnings": warnings,
        "empty": compared_volume == 0,
        "sample": any(row.get("sample") for row in rows),
        "mock_sentiment": mock_sentiment,
        "sentiment_providers": providers,
    }


def compare_cohorts_csv(*, org_id: str, cohorts: list[dict[str, Any]]) -> str:
    payload = compare_cohorts(org_id=org_id, cohorts=cohorts)
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(CSV_COLUMNS))
    writer.writeheader()
    sample = "yes" if payload.get("sample") else "no"
    mock_sentiment = "yes" if payload.get("mock_sentiment") else "no"
    for cohort in payload.get("cohorts") or []:
        themes = "; ".join(
            f"{item['name']} ({item['mention_count']})"
            for item in (cohort.get("top_themes") or [])
        )
        writer.writerow(
            {
                column: csv_safe_cell(value)
                for column, value in {
                    "row_type": "cohort",
                    "cohort": cohort.get("label"),
                    "kind": cohort.get("kind"),
                    "volume": cohort.get("volume"),
                    "sample_size": cohort.get("sample_size"),
                    "share_of_voice": cohort.get("share_of_voice"),
                    "positive": cohort.get("positive"),
                    "neutral": cohort.get("neutral"),
                    "negative": cohort.get("negative"),
                    "positive_share": cohort.get("positive_share"),
                    "neutral_share": cohort.get("neutral_share"),
                    "negative_share": cohort.get("negative_share"),
                    "top_themes": themes,
                    "warnings": " ".join(cohort.get("warnings") or []),
                    "mention_id": "",
                    "mention_source": "",
                    "mention_url": "",
                    "mention_body": "",
                    "sample": sample,
                    "mock_sentiment": mock_sentiment,
                }.items()
            }
        )
        for mention in cohort.get("source_mentions") or []:
            writer.writerow(
                {
                    column: csv_safe_cell(value)
                    for column, value in {
                        "row_type": "mention",
                        "cohort": cohort.get("label"),
                        "kind": cohort.get("kind"),
                        "volume": "",
                        "sample_size": "",
                        "share_of_voice": "",
                        "positive": "",
                        "neutral": "",
                        "negative": "",
                        "positive_share": "",
                        "neutral_share": "",
                        "negative_share": "",
                        "top_themes": "",
                        "warnings": "",
                        "mention_id": mention.get("id"),
                        "mention_source": mention.get("source"),
                        "mention_url": mention.get("url"),
                        "mention_body": mention.get("body"),
                        "sample": sample,
                        "mock_sentiment": mock_sentiment,
                    }.items()
                }
            )
    return buffer.getvalue()
