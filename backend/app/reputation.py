"""Org-scoped reputation shares for scored mentions."""

from __future__ import annotations

from typing import Any

from app.db import get_connection
from app.org_scope import require_org_id

FORMULA = {
    "positive_share": "positive / (positive + neutral + negative)",
    "neutral_share": "neutral / (positive + neutral + negative)",
    "negative_share": "negative / (positive + neutral + negative)",
    "scored": "positive + neutral + negative",
}


def _share(part: int, scored: int) -> float:
    if scored <= 0:
        return 0.0
    return round(part / scored, 4)


def build_reputation(*, org_id: str, query_id: int | None = None) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    filters = ["m.org_id = %s", "m.sentiment_label is not null"]
    params: list[Any] = [scoped_org_id]
    if query_id is not None:
        filters.append(
            """
            exists (
              select 1
              from public.query_matches qm
              where qm.org_id = m.org_id
                and qm.query_id = %s
                and qm.mention_id = m.id
            )
            """
        )
        params.append(query_id)
    where_sql = " and ".join(filters)

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                select
                  count(*) filter (where m.sentiment_label = 'positive') as positive,
                  count(*) filter (where m.sentiment_label = 'neutral') as neutral,
                  count(*) filter (where m.sentiment_label = 'negative') as negative
                from public.mentions m
                where {where_sql}
                """,
                params,
            )
            row = dict(cur.fetchone() or {})

    positive = int(row.get("positive") or 0)
    neutral = int(row.get("neutral") or 0)
    negative = int(row.get("negative") or 0)
    scored = positive + neutral + negative
    return {
        "org_id": scoped_org_id,
        "query_id": query_id,
        "positive": positive,
        "neutral": neutral,
        "negative": negative,
        "scored": scored,
        "positive_share": _share(positive, scored),
        "neutral_share": _share(neutral, scored),
        "negative_share": _share(negative, scored),
        "formula": FORMULA,
    }
