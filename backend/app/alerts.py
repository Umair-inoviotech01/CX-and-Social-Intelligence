"""Org-scoped alert rules and evaluation after sync."""

from __future__ import annotations

import hashlib
from datetime import date, timedelta
from typing import Any

from fastapi import HTTPException
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

from app.db import get_connection
from app.org_scope import require_org_id
from app.reputation import build_reputation

ALLOWED_KINDS = {"new_matches", "volume_spike", "negative_share"}
DEFAULT_VOLUME_THRESHOLD = 1.0
DEFAULT_NEGATIVE_THRESHOLD = 0.3


def _as_float(value: Any, default: float) -> float:
    if value is None or str(value).strip() == "":
        return default
    return float(value)


def _match_key(row: dict[str, Any]) -> str:
    mention_id = row.get("mention_id") or 0
    asset_id = row.get("asset_id") or 0
    return f"{int(row['query_id'])}:{int(mention_id)}:{int(asset_id)}:{row['matched_in']}"


def _require_query(*, org_id: str, query_id: int) -> None:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                select id
                from public.listening_queries
                where id = %s
                  and org_id = %s
                """,
                (query_id, org_id),
            )
            if cur.fetchone() is None:
                raise HTTPException(status_code=404, detail="Listening query not found")


def _current_match_keys(*, org_id: str, query_id: int) -> list[str]:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                select query_id, mention_id, asset_id, matched_in
                from public.query_matches
                where org_id = %s
                  and query_id = %s
                """,
                (org_id, query_id),
            )
            rows = [dict(row) for row in cur.fetchall()]
    return sorted({_match_key(row) for row in rows})


def list_alert_rules(*, org_id: str) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                select r.id, r.org_id, r.name, r.kind, r.query_id, r.threshold,
                       r.min_count, r.enabled, r.created_at, r.updated_at,
                       q.name as query_name
                from public.alert_rules r
                left join public.listening_queries q
                  on q.id = r.query_id
                 and q.org_id = r.org_id
                where r.org_id = %s
                order by r.id desc
                """,
                (scoped_org_id,),
            )
            rows = [dict(row) for row in cur.fetchall()]
    return {"org_id": scoped_org_id, "rules": rows}


def create_alert_rule(
    *,
    org_id: str,
    name: str,
    kind: str,
    query_id: int | None = None,
    threshold: float | None = None,
    min_count: int = 1,
) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    cleaned_name = (name or "").strip()
    cleaned_kind = (kind or "").strip().lower()
    if not cleaned_name:
        raise HTTPException(status_code=400, detail="name is required")
    if cleaned_kind not in ALLOWED_KINDS:
        raise HTTPException(
            status_code=400,
            detail="kind must be new_matches, volume_spike, or negative_share",
        )
    if min_count < 1:
        raise HTTPException(status_code=400, detail="min_count must be 1 or greater")
    if cleaned_kind == "new_matches" and query_id is None:
        raise HTTPException(status_code=400, detail="query_id is required for new_matches")
    if query_id is not None:
        _require_query(org_id=scoped_org_id, query_id=query_id)

    if cleaned_kind == "volume_spike":
        resolved_threshold = _as_float(threshold, DEFAULT_VOLUME_THRESHOLD)
        if resolved_threshold <= 0:
            raise HTTPException(status_code=400, detail="threshold must be greater than 0")
    elif cleaned_kind == "negative_share":
        resolved_threshold = _as_float(threshold, DEFAULT_NEGATIVE_THRESHOLD)
        if resolved_threshold <= 0 or resolved_threshold > 1:
            raise HTTPException(
                status_code=400,
                detail="threshold must be greater than 0 and at most 1",
            )
    else:
        resolved_threshold = None

    state: dict[str, Any] = {}
    if cleaned_kind == "new_matches" and query_id is not None:
        state["seen_keys"] = _current_match_keys(org_id=scoped_org_id, query_id=query_id)

    with get_connection() as conn:
        with conn.cursor() as cur:
            try:
                cur.execute(
                    """
                    insert into public.alert_rules (
                      org_id, name, kind, query_id, threshold, min_count, state
                    )
                    values (%s, %s, %s, %s, %s, %s, %s)
                    returning id, org_id, name, kind, query_id, threshold,
                              min_count, enabled, created_at, updated_at
                    """,
                    (
                        scoped_org_id,
                        cleaned_name,
                        cleaned_kind,
                        query_id,
                        resolved_threshold,
                        min_count,
                        Jsonb(state),
                    ),
                )
            except UniqueViolation as exc:
                conn.rollback()
                raise HTTPException(
                    status_code=409,
                    detail="An alert rule with that name already exists",
                ) from exc
            row = dict(cur.fetchone())
        conn.commit()
    return row


def list_alerts(*, org_id: str) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                select a.id, a.org_id, a.rule_id, a.kind, a.title, a.body, a.payload,
                       a.fingerprint, a.created_at, a.read_at, r.name as rule_name
                from public.alerts a
                join public.alert_rules r
                  on r.id = a.rule_id
                 and r.org_id = a.org_id
                where a.org_id = %s
                order by a.created_at desc, a.id desc
                """,
                (scoped_org_id,),
            )
            rows = [dict(row) for row in cur.fetchall()]
            cur.execute(
                """
                select count(*) as unread
                from public.alerts
                where org_id = %s
                  and read_at is null
                """,
                (scoped_org_id,),
            )
            unread = int(cur.fetchone()["unread"])
    return {"org_id": scoped_org_id, "unread": unread, "alerts": rows}


def mark_alert_read(*, org_id: str, alert_id: int) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                update public.alerts
                set read_at = coalesce(read_at, now())
                where id = %s
                  and org_id = %s
                returning id, org_id, rule_id, kind, title, body, payload,
                          fingerprint, created_at, read_at
                """,
                (alert_id, scoped_org_id),
            )
            row = cur.fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="Alert not found")
        conn.commit()
    return dict(row)


def _insert_alert(
    *,
    org_id: str,
    rule_id: int,
    kind: str,
    title: str,
    body: str,
    payload: dict[str, Any],
    fingerprint: str,
) -> bool:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                insert into public.alerts (
                  org_id, rule_id, kind, title, body, payload, fingerprint
                )
                values (%s, %s, %s, %s, %s, %s, %s)
                on conflict (org_id, rule_id, fingerprint) do nothing
                returning id
                """,
                (org_id, rule_id, kind, title, body, Jsonb(payload), fingerprint),
            )
            inserted = cur.fetchone() is not None
        conn.commit()
    return inserted


def _update_rule_state(*, org_id: str, rule_id: int, state: dict[str, Any]) -> None:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                update public.alert_rules
                set state = %s,
                    updated_at = now()
                where id = %s
                  and org_id = %s
                """,
                (Jsonb(state), rule_id, org_id),
            )
        conn.commit()


def _mention_filters(
    *,
    org_id: str,
    query_id: int | None,
) -> tuple[str, list[Any]]:
    filters = ["m.org_id = %s"]
    params: list[Any] = [org_id]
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
    return " and ".join(filters), params


def _daily_volumes(
    *,
    org_id: str,
    query_id: int | None,
    start: date,
    end: date,
) -> dict[date, int]:
    where_sql, params = _mention_filters(org_id=org_id, query_id=query_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                select date(m.published_at) as day, count(*) as volume
                from public.mentions m
                where {where_sql}
                  and m.published_at >= %s
                  and m.published_at < (%s::date + interval '1 day')
                group by date(m.published_at)
                """,
                [*params, start, end],
            )
            rows = [dict(row) for row in cur.fetchall()]
    volumes: dict[date, int] = {}
    for row in rows:
        day = row["day"]
        if not isinstance(day, date):
            day = date.fromisoformat(str(day)[:10])
        volumes[day] = int(row["volume"])
    return volumes


def evaluate_volume_spike(rule: dict[str, Any], *, today: date) -> dict[str, Any] | None:
    org_id = str(rule["org_id"])
    query_id = int(rule["query_id"]) if rule.get("query_id") is not None else None
    min_count = int(rule.get("min_count") or 1)
    threshold = _as_float(rule.get("threshold"), DEFAULT_VOLUME_THRESHOLD)
    start = today - timedelta(days=7)
    volumes = _daily_volumes(
        org_id=org_id,
        query_id=query_id,
        start=start,
        end=today,
    )
    today_count = int(volumes.get(today, 0))
    previous = [int(volumes.get(today - timedelta(days=offset), 0)) for offset in range(1, 8)]
    average = sum(previous) / 7
    if today_count < min_count:
        return None
    if average > 0 and today_count <= (threshold * average):
        return None
    payload = {
        "today": today.isoformat(),
        "today_count": today_count,
        "seven_day_average": round(average, 4),
        "threshold": threshold,
        "min_count": min_count,
        "query_id": query_id,
        "formula": "today_count > threshold * seven_day_average and today_count >= min_count",
    }
    return {
        "fingerprint": f"volume_spike:{today.isoformat()}",
        "title": "Volume spike",
        "body": (
            f"Today has {today_count} mentions, above {threshold} × "
            f"the 7-day average of {round(average, 2)} "
            f"(minimum {min_count})."
        ),
        "payload": payload,
    }


def evaluate_negative_share(rule: dict[str, Any], *, today: date) -> dict[str, Any] | None:
    org_id = str(rule["org_id"])
    query_id = int(rule["query_id"]) if rule.get("query_id") is not None else None
    min_count = int(rule.get("min_count") or 1)
    threshold = _as_float(rule.get("threshold"), DEFAULT_NEGATIVE_THRESHOLD)
    reputation = build_reputation(org_id=org_id, query_id=query_id)
    scored = int(reputation["scored"])
    share = float(reputation["negative_share"])
    if scored < min_count or share <= threshold:
        return None
    payload = {
        "today": today.isoformat(),
        "negative": reputation["negative"],
        "scored": scored,
        "negative_share": share,
        "threshold": threshold,
        "min_count": min_count,
        "query_id": query_id,
        "formula": reputation["formula"]["negative_share"],
    }
    return {
        "fingerprint": f"negative_share:{today.isoformat()}",
        "title": "Negative share above threshold",
        "body": (
            f"Negative share is {share:.1%} "
            f"({reputation['negative']} / {scored}), "
            f"above the threshold of {threshold:.1%}."
        ),
        "payload": payload,
    }


def evaluate_new_matches(rule: dict[str, Any]) -> dict[str, Any] | None:
    org_id = str(rule["org_id"])
    query_id = rule.get("query_id")
    if query_id is None:
        return None
    query_id = int(query_id)
    state = dict(rule.get("state") or {})
    seen = {str(key) for key in (state.get("seen_keys") or [])}
    current = _current_match_keys(org_id=org_id, query_id=query_id)
    new_keys = [key for key in current if key not in seen]
    state["seen_keys"] = sorted(seen.union(current))
    _update_rule_state(org_id=org_id, rule_id=int(rule["id"]), state=state)
    if not new_keys:
        return None
    digest = hashlib.sha256("|".join(new_keys).encode("utf-8")).hexdigest()
    payload = {
        "query_id": query_id,
        "new_count": len(new_keys),
        "match_keys": new_keys,
    }
    return {
        "fingerprint": f"new_matches:{digest}",
        "title": "New listening matches",
        "body": f"{len(new_keys)} new match{'es' if len(new_keys) != 1 else ''} for this query.",
        "payload": payload,
    }


def evaluate_org_alerts(*, org_id: str, today: date | None = None) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    evaluation_day = today or date.today()
    created = 0
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                select id, org_id, name, kind, query_id, threshold, min_count,
                       enabled, state
                from public.alert_rules
                where org_id = %s
                  and enabled = true
                order by id
                """,
                (scoped_org_id,),
            )
            rules = [dict(row) for row in cur.fetchall()]

    for rule in rules:
        kind = str(rule["kind"])
        result = None
        if kind == "new_matches":
            result = evaluate_new_matches(rule)
        elif kind == "volume_spike":
            result = evaluate_volume_spike(rule, today=evaluation_day)
        elif kind == "negative_share":
            result = evaluate_negative_share(rule, today=evaluation_day)
        if result is None:
            continue
        inserted = _insert_alert(
            org_id=scoped_org_id,
            rule_id=int(rule["id"]),
            kind=kind,
            title=result["title"],
            body=result["body"],
            payload=result["payload"],
            fingerprint=result["fingerprint"],
        )
        if inserted:
            created += 1
    return {"org_id": scoped_org_id, "created": created, "evaluated": len(rules)}
