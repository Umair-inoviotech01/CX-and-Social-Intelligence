"""Persist mention sentiment and allow manual label correction."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException

from app.db import get_connection
from app.org_scope import require_org_id
from app.sentiment import get_sentiment_provider

ALLOWED_LABELS = {"positive", "neutral", "negative"}


def score_mention_text(*, org_id: str, mention_id: int, text: str) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    result = get_sentiment_provider(for_real_mention=True).analyze(text or "")
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                update public.mentions
                set sentiment_label = %s,
                    sentiment_score = %s,
                    sentiment_topic = %s,
                    sentiment_provider = %s
                where id = %s
                  and org_id = %s
                  and sentiment_corrected = false
                returning id, org_id, sentiment_label, sentiment_score,
                          sentiment_topic, sentiment_provider, sentiment_corrected
                """,
                (
                    result["label"],
                    result["score"],
                    result["topic"],
                    result["provider"],
                    mention_id,
                    scoped_org_id,
                ),
            )
            row = cur.fetchone()
        conn.commit()
    return dict(row) if row else {"id": mention_id, "org_id": scoped_org_id, **result}


def score_missing_mentions(*, org_id: str) -> int:
    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                select id, body
                from public.mentions
                where org_id = %s
                  and sentiment_corrected = false
                  and sentiment_label is null
                """,
                (scoped_org_id,),
            )
            rows = [dict(row) for row in cur.fetchall()]
    scored = 0
    for row in rows:
        score_mention_text(
            org_id=scoped_org_id,
            mention_id=int(row["id"]),
            text=str(row.get("body") or ""),
        )
        scored += 1
    return scored


def correct_mention_sentiment(
    *,
    org_id: str,
    mention_id: int,
    label: str,
    topic: str | None = None,
) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    cleaned = (label or "").strip().lower()
    if cleaned not in ALLOWED_LABELS:
        raise HTTPException(
            status_code=400,
            detail="label must be positive, neutral, or negative",
        )
    cleaned_topic = (topic or "").strip() or None
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                update public.mentions
                set sentiment_label = %s,
                    sentiment_score = 1,
                    sentiment_topic = coalesce(%s, sentiment_topic, 'general'),
                    sentiment_provider = 'manual',
                    sentiment_corrected = true
                where id = %s
                  and org_id = %s
                returning id, org_id, source_id, author, body, published_at, url,
                          sentiment_label, sentiment_score, sentiment_topic,
                          sentiment_provider, sentiment_corrected
                """,
                (cleaned, cleaned_topic, mention_id, scoped_org_id),
            )
            row = cur.fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="Mention not found")
        conn.commit()
    return dict(row)
