"""In-memory store used by the media-to-alert end-to-end tests."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

LEXEME_RE = re.compile(r"'([^']+)'")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _unwrap(value: Any) -> Any:
    return getattr(value, "obj", value)


def _norm(sql: str) -> str:
    return " ".join(sql.split()).lower()


def _matches_tsquery(text: str, tsquery: str) -> bool:
    haystack = (text or "").lower()
    lexemes = [item.lower() for item in LEXEME_RE.findall(tsquery or "")]
    if not lexemes:
        return False
    if "<->" in (tsquery or ""):
        return " ".join(lexemes) in haystack
    if "|" in (tsquery or "") and "&" not in (tsquery or ""):
        return any(lexeme in haystack for lexeme in lexemes)
    return all(lexeme in haystack for lexeme in lexemes)


class E2EStore:
    def __init__(self) -> None:
        self.next_ids = {
            "media_assets": 1,
            "media_findings": 1,
            "media_keyframes": 1,
            "listening_queries": 1,
            "query_matches": 1,
            "alert_rules": 1,
            "alerts": 1,
            "jobs": 1,
            "mentions": 30,
            "sync_runs": 1,
            "mention_tags": 1,
            "themes": 1,
            "mention_themes": 1,
            "tags": 1,
        }
        self.tags: list[dict[str, Any]] = []
        self.tag_rules: list[dict[str, Any]] = []
        self.mention_tags: list[dict[str, Any]] = []
        self.themes: list[dict[str, Any]] = []
        self.mention_themes: list[dict[str, Any]] = []
        self.sources = [
            {"id": 1, "org_id": 1, "type": "youtube", "query": "dashboard"},
            {"id": 2, "org_id": 2, "type": "youtube", "query": "other"},
        ]
        self.mentions = [
            {
                "id": 10,
                "org_id": 1,
                "source_id": 1,
                "external_id": "m-10",
                "author": "guest",
                "body": "The wait was awful",
                "published_at": "2026-12-31T12:00:00Z",
                "url": None,
                "sentiment_label": None,
                "sentiment_score": None,
                "sentiment_topic": None,
                "sentiment_provider": None,
                "sentiment_corrected": False,
            },
            {
                "id": 20,
                "org_id": 2,
                "source_id": 2,
                "external_id": "m-20",
                "author": "other",
                "body": "Org two mention",
                "published_at": "2026-12-31T12:00:00Z",
                "url": None,
                "sentiment_label": None,
                "sentiment_score": None,
                "sentiment_topic": None,
                "sentiment_provider": None,
                "sentiment_corrected": False,
            },
        ]
        self.media_assets: list[dict[str, Any]] = []
        self.media_findings: list[dict[str, Any]] = []
        self.media_keyframes: list[dict[str, Any]] = []
        self.listening_queries: list[dict[str, Any]] = []
        self.query_matches: list[dict[str, Any]] = []
        self.alert_rules: list[dict[str, Any]] = []
        self.alerts: list[dict[str, Any]] = []
        self.jobs: list[dict[str, Any]] = []
        self.sync_runs: list[dict[str, Any]] = []

    def next_id(self, table: str) -> int:
        value = self.next_ids[table]
        self.next_ids[table] = value + 1
        return value


class FakeCursor:
    def __init__(self, store: E2EStore) -> None:
        self.store = store
        self.rowcount = 0
        self._rows: list[dict[str, Any]] = []

    def execute(self, sql: str, params: tuple[Any, ...] | list[Any] | None = None) -> None:
        params = tuple(params or ())
        sql_n = _norm(sql)
        self._rows = []
        self.rowcount = 0

        if "websearch_to_tsquery" in sql_n:
            self._search_mentions(sql_n, params, count_only="count(*)" in sql_n)
            return

        if "to_tsquery" in sql_n:
            tsquery, mention_org, finding_org = params
            self._rows = self._find_matches(str(tsquery), str(mention_org), str(finding_org))
            return

        if "from public.tags" in sql_n and "insert into" not in sql_n:
            if "where id = %s" in sql_n:
                tag_id, org_id = params[:2]
                self._rows = [
                    dict(row)
                    for row in self.store.tags
                    if int(row["id"]) == int(tag_id) and str(row["org_id"]) == str(org_id)
                ]
                return
            org_id = params[0]
            rows = [
                dict(row)
                for row in self.store.tags
                if str(row["org_id"]) == str(org_id)
            ]
            if "type in ('brand', 'competitor', 'product', 'location')" in sql_n:
                rows = [
                    row
                    for row in rows
                    if row.get("type") in {"brand", "competitor", "product", "location"}
                ]
            self._rows = rows
            return

        if "from public.sources" in sql_n and "distinct type" in sql_n:
            org_id = params[0]
            types = sorted(
                {
                    str(row["type"])
                    for row in self.store.sources
                    if str(row["org_id"]) == str(org_id)
                }
            )
            self._rows = [{"type": item} for item in types]
            return

        if "count(*) as volume" in sql_n and "from public.mentions m" in sql_n:
            rows = self._cohort_mentions(sql_n, params)
            self._rows = [
                {
                    "volume": len(rows),
                    "positive": sum(1 for row in rows if row.get("sentiment_label") == "positive"),
                    "neutral": sum(1 for row in rows if row.get("sentiment_label") == "neutral"),
                    "negative": sum(1 for row in rows if row.get("sentiment_label") == "negative"),
                }
            ]
            return

        if "join public.mention_themes" in sql_n and "from public.mentions m" in sql_n:
            mentions = {int(row["id"]) for row in self._cohort_mentions(sql_n, params[:-1])}
            org_id = str(params[0])
            counts: dict[int, dict[str, Any]] = {}
            themes = {
                int(row["id"]): row
                for row in self.store.themes
                if str(row["org_id"]) == org_id and row.get("merged_into_id") is None
            }
            for link in self.store.mention_themes:
                if str(link["org_id"]) != org_id or int(link["mention_id"]) not in mentions:
                    continue
                theme = themes.get(int(link["theme_id"]))
                if theme is None:
                    continue
                current = counts.setdefault(
                    int(theme["id"]),
                    {"id": theme["id"], "name": theme["name"], "mention_count": 0},
                )
                current["mention_count"] += 1
            limit = int(params[-1])
            self._rows = sorted(
                counts.values(),
                key=lambda row: (-int(row["mention_count"]), str(row["name"]), int(row["id"])),
            )[:limit]
            return

        if (
            "m.sentiment_provider" in sql_n
            and "from public.mentions m" in sql_n
            and "limit %s" in sql_n
            and "offset" not in sql_n
        ):
            rows = self._cohort_mentions(sql_n, params[:-1])
            sources = {int(row["id"]): row for row in self.store.sources}
            limit = int(params[-1])
            ordered = sorted(rows, key=lambda row: int(row["id"]), reverse=True)[:limit]
            self._rows = []
            for row in ordered:
                source = sources.get(int(row["source_id"]))
                self._rows.append(
                    {
                        "id": row["id"],
                        "body": row.get("body"),
                        "url": row.get("url"),
                        "author": row.get("author"),
                        "published_at": row.get("published_at"),
                        "sentiment_label": row.get("sentiment_label"),
                        "sentiment_provider": row.get("sentiment_provider"),
                        "source": source["type"] if source else None,
                    }
                )
            return

        if "from public.sources" in sql_n and "where id = %s" in sql_n:
            source_id, org_id = params
            self._rows = [
                dict(row)
                for row in self.store.sources
                if int(row["id"]) == int(source_id) and str(row["org_id"]) == str(org_id)
            ]
            return

        if "insert into public.mentions" in sql_n:
            (
                org_id,
                source_id,
                external_id,
                author,
                author_url,
                body,
                published_at,
                url,
                item_type,
                media_links,
            ) = params
            exists = any(
                str(row["org_id"]) == str(org_id)
                and int(row["source_id"]) == int(source_id)
                and row["external_id"] == external_id
                for row in self.store.mentions
            )
            if exists:
                self.rowcount = 0
                return
            mention = {
                "id": self.store.next_id("mentions"),
                "org_id": int(org_id),
                "source_id": int(source_id),
                "external_id": external_id,
                "author": author,
                "author_url": author_url,
                "body": body,
                "published_at": published_at,
                "url": url,
                "item_type": item_type,
                "media_links": _unwrap(media_links) if not isinstance(media_links, str) else media_links,
                "sentiment_label": None,
                "sentiment_score": None,
                "sentiment_topic": None,
                "sentiment_provider": None,
                "sentiment_corrected": False,
            }
            if isinstance(mention["media_links"], str):
                import json

                mention["media_links"] = json.loads(mention["media_links"])
            self.store.mentions.append(mention)
            self.rowcount = 1
            return

        if "update public.sources" in sql_n and "set cursor" in sql_n:
            cursor, source_id, org_id = params
            for row in self.store.sources:
                if int(row["id"]) == int(source_id) and str(row["org_id"]) == str(org_id):
                    row["cursor"] = cursor
                    self.rowcount = 1
                    return
            return

        if "update public.sync_runs" in sql_n:
            self.rowcount = 1
            return

        if "from public.mentions" in sql_n and "external_id = %s" in sql_n:
            org_id, source_id, external_id = params
            self._rows = [
                {"id": row["id"]}
                for row in self.store.mentions
                if str(row["org_id"]) == str(org_id)
                and int(row["source_id"]) == int(source_id)
                and row["external_id"] == external_id
            ]
            return

        if "from public.media_assets" in sql_n and "source_url = %s" in sql_n:
            org_id, mention_id, url = params
            self._rows = [
                {"id": row["id"]}
                for row in self.store.media_assets
                if str(row["org_id"]) == str(org_id)
                and int(row.get("mention_id") or 0) == int(mention_id)
                and row.get("source_url") == url
            ]
            return

        if "update public.media_assets" in sql_n and "source_url" in sql_n:
            url, asset_id, org_id = params
            for row in self.store.media_assets:
                if int(row["id"]) == int(asset_id) and str(row["org_id"]) == str(org_id):
                    row["source_url"] = url
                    self.rowcount = 1
                    return
            return

        if "pgmq.send" in sql_n:
            msg_id = self.store.next_id("jobs")
            self.store.jobs.append({"msg_id": msg_id, "message": _unwrap(params[1])})
            self._rows = [{"msg_id": msg_id}]
            self.rowcount = 1
            return

        if "from public.mentions" in sql_n and "where id = %s" in sql_n and "org_id = %s" in sql_n:
            mention_id, org_id = params
            self._rows = [
                {"id": row["id"]}
                for row in self.store.mentions
                if int(row["id"]) == int(mention_id) and str(row["org_id"]) == str(org_id)
            ]
            return

        if "insert into public.media_assets" in sql_n:
            org_id, mention_id, media_type, storage_path, content_type, byte_size = params
            asset = {
                "id": self.store.next_id("media_assets"),
                "org_id": int(org_id),
                "mention_id": mention_id,
                "type": media_type,
                "storage_path": storage_path,
                "status": "queued",
                "error": None,
                "content_type": content_type,
                "byte_size": byte_size,
                "created_at": _now(),
                "updated_at": _now(),
            }
            self.store.media_assets.append(asset)
            self._rows = [dict(asset)]
            self.rowcount = 1
            return

        if "from public.media_assets" in sql_n and "where org_id = %s" in sql_n and "order by id desc" in sql_n:
            org_id = params[0]
            rows = [dict(row) for row in self.store.media_assets if str(row["org_id"]) == str(org_id)]
            self._rows = sorted(rows, key=lambda row: int(row["id"]), reverse=True)
            return

        if "from public.media_assets" in sql_n and "where id = %s" in sql_n and "org_id = %s" in sql_n:
            asset_id, org_id = params
            self._rows = [
                dict(row)
                for row in self.store.media_assets
                if int(row["id"]) == int(asset_id) and str(row["org_id"]) == str(org_id)
            ]
            return

        if "update public.media_assets" in sql_n and "status = 'processing'" in sql_n:
            asset_id, org_id = params
            self.rowcount = self._update_asset(asset_id, org_id, status="processing", error=None)
            return

        if "update public.media_assets" in sql_n and "status = 'ready'" in sql_n:
            asset_id, org_id = params
            self.rowcount = self._update_asset(asset_id, org_id, status="ready", error=None)
            return

        if "update public.media_assets" in sql_n and "status = 'failed'" in sql_n:
            error, asset_id, org_id = params
            self.rowcount = self._update_asset(asset_id, org_id, status="failed", error=error)
            return

        if "delete from public.media_findings" in sql_n:
            asset_id, org_id = params
            before = len(self.store.media_findings)
            self.store.media_findings = [
                row
                for row in self.store.media_findings
                if not (int(row["asset_id"]) == int(asset_id) and str(row["org_id"]) == str(org_id))
            ]
            self.rowcount = before - len(self.store.media_findings)
            return

        if "insert into public.media_findings" in sql_n:
            (
                org_id,
                asset_id,
                kind,
                text,
                confidence,
                box,
                start_sec,
                end_sec,
                provider,
            ) = params
            finding = {
                "id": self.store.next_id("media_findings"),
                "org_id": int(org_id),
                "asset_id": int(asset_id),
                "kind": kind,
                "text": text,
                "confidence": confidence,
                "box": _unwrap(box),
                "start_sec": start_sec,
                "end_sec": end_sec,
                "provider": provider,
                "review_status": "pending",
                "created_at": _now(),
            }
            self.store.media_findings.append(finding)
            self.rowcount = 1
            return

        if "from public.media_findings" in sql_n:
            asset_id, org_id = params
            self._rows = [
                dict(row)
                for row in self.store.media_findings
                if int(row["asset_id"]) == int(asset_id) and str(row["org_id"]) == str(org_id)
            ]
            return

        if "from public.media_keyframes" in sql_n and sql_n.startswith("select storage_path"):
            asset_id, org_id = params
            self._rows = [
                {"storage_path": row["storage_path"]}
                for row in self.store.media_keyframes
                if int(row["asset_id"]) == int(asset_id) and str(row["org_id"]) == str(org_id)
            ]
            return

        if "from public.media_keyframes" in sql_n:
            asset_id, org_id = params
            self._rows = [
                dict(row)
                for row in self.store.media_keyframes
                if int(row["asset_id"]) == int(asset_id) and str(row["org_id"]) == str(org_id)
            ]
            return

        if "delete from public.media_keyframes" in sql_n:
            asset_id, org_id = params
            self.store.media_keyframes = [
                row
                for row in self.store.media_keyframes
                if not (int(row["asset_id"]) == int(asset_id) and str(row["org_id"]) == str(org_id))
            ]
            return

        if "insert into public.listening_queries" in sql_n:
            org_id, name, query_text, tsquery = params
            existing = next(
                (
                    row
                    for row in self.store.listening_queries
                    if str(row["org_id"]) == str(org_id) and row["name"] == name
                ),
                None,
            )
            if existing is None:
                existing = {
                    "id": self.store.next_id("listening_queries"),
                    "org_id": int(org_id),
                    "name": name,
                    "query_text": query_text,
                    "tsquery": tsquery,
                    "created_at": _now(),
                    "updated_at": _now(),
                }
                self.store.listening_queries.append(existing)
            else:
                existing["query_text"] = query_text
                existing["tsquery"] = tsquery
                existing["updated_at"] = _now()
            self._rows = [dict(existing)]
            self.rowcount = 1
            return

        if "from public.listening_queries" in sql_n and "where org_id = %s" in sql_n and "order by id desc" in sql_n:
            org_id = params[0]
            rows = [
                dict(row)
                for row in self.store.listening_queries
                if str(row["org_id"]) == str(org_id)
            ]
            self._rows = sorted(rows, key=lambda row: int(row["id"]), reverse=True)
            return

        if "from public.listening_queries" in sql_n and "where id = %s" in sql_n:
            query_id, org_id = params
            self._rows = [
                dict(row)
                for row in self.store.listening_queries
                if int(row["id"]) == int(query_id) and str(row["org_id"]) == str(org_id)
            ]
            return

        if "delete from public.query_matches" in sql_n:
            query_id, org_id = params
            self.store.query_matches = [
                row
                for row in self.store.query_matches
                if not (int(row["query_id"]) == int(query_id) and str(row["org_id"]) == str(org_id))
            ]
            return

        if "insert into public.query_matches" in sql_n:
            org_id, query_id, mention_id, asset_id, matched_in = params
            row = {
                "id": self.store.next_id("query_matches"),
                "org_id": int(org_id),
                "query_id": int(query_id),
                "mention_id": mention_id,
                "asset_id": asset_id,
                "matched_in": matched_in,
                "created_at": _now(),
            }
            self.store.query_matches.append(row)
            self.rowcount = 1
            return

        if "from public.query_matches" in sql_n and "matched_in" in sql_n and "query_id = %s" in sql_n and "order by id desc" not in sql_n:
            org_id, query_id = params
            self._rows = [
                dict(row)
                for row in self.store.query_matches
                if str(row["org_id"]) == str(org_id) and int(row["query_id"]) == int(query_id)
            ]
            return

        if "from public.query_matches" in sql_n:
            query_id, org_id = params
            rows = [
                dict(row)
                for row in self.store.query_matches
                if int(row["query_id"]) == int(query_id) and str(row["org_id"]) == str(org_id)
            ]
            self._rows = sorted(rows, key=lambda row: int(row["id"]), reverse=True)
            return

        if "from public.mentions" in sql_n and "sentiment_label is null" in sql_n:
            org_id = params[0]
            self._rows = [
                {"id": row["id"], "body": row["body"]}
                for row in self.store.mentions
                if str(row["org_id"]) == str(org_id)
                and not row["sentiment_corrected"]
                and row["sentiment_label"] is None
            ]
            return

        if "update public.mentions" in sql_n and "sentiment_corrected = false" in sql_n:
            label, score, topic, provider, mention_id, org_id = params
            for row in self.store.mentions:
                if (
                    int(row["id"]) == int(mention_id)
                    and str(row["org_id"]) == str(org_id)
                    and not row["sentiment_corrected"]
                ):
                    row["sentiment_label"] = label
                    row["sentiment_score"] = score
                    row["sentiment_topic"] = topic
                    row["sentiment_provider"] = provider
                    self._rows = [dict(row)]
                    self.rowcount = 1
                    return
            return

        if "select count(*) as total" in sql_n and "from public.mentions" in sql_n:
            self._search_mentions(sql_n, params, count_only=True)
            return

        if "from public.mentions" in sql_n and "sentiment_label" in sql_n and "limit %s offset %s" in sql_n:
            self._search_mentions(sql_n, params)
            return

        if "count(*) filter" in sql_n and "from public.mentions m" in sql_n:
            org_id = params[0]
            query_id = params[1] if len(params) > 1 else None
            rows = [
                row
                for row in self.store.mentions
                if str(row["org_id"]) == str(org_id) and row["sentiment_label"]
            ]
            if query_id is not None:
                matched_ids = {
                    int(match["mention_id"])
                    for match in self.store.query_matches
                    if str(match["org_id"]) == str(org_id)
                    and int(match["query_id"]) == int(query_id)
                    and match.get("mention_id") is not None
                }
                rows = [row for row in rows if int(row["id"]) in matched_ids]
            self._rows = [
                {
                    "positive": sum(1 for row in rows if row["sentiment_label"] == "positive"),
                    "neutral": sum(1 for row in rows if row["sentiment_label"] == "neutral"),
                    "negative": sum(1 for row in rows if row["sentiment_label"] == "negative"),
                }
            ]
            return

        if "insert into public.alert_rules" in sql_n:
            org_id, name, kind, query_id, threshold, min_count, state = params
            if any(
                str(row["org_id"]) == str(org_id) and row["name"] == name
                for row in self.store.alert_rules
            ):
                from psycopg.errors import UniqueViolation

                raise UniqueViolation("alert_rules_org_name_unique")
            rule = {
                "id": self.store.next_id("alert_rules"),
                "org_id": int(org_id),
                "name": name,
                "kind": kind,
                "query_id": query_id,
                "threshold": threshold,
                "min_count": min_count,
                "enabled": True,
                "state": _unwrap(state) or {},
                "created_at": _now(),
                "updated_at": _now(),
            }
            self.store.alert_rules.append(rule)
            self._rows = [dict(rule)]
            self.rowcount = 1
            return

        if "from public.alert_rules r" in sql_n:
            org_id = params[0]
            rows = []
            for rule in self.store.alert_rules:
                if str(rule["org_id"]) != str(org_id):
                    continue
                item = dict(rule)
                query = next(
                    (
                        query
                        for query in self.store.listening_queries
                        if rule.get("query_id") is not None
                        and int(query["id"]) == int(rule["query_id"])
                        and str(query["org_id"]) == str(org_id)
                    ),
                    None,
                )
                item["query_name"] = query["name"] if query else None
                rows.append(item)
            self._rows = sorted(rows, key=lambda row: int(row["id"]), reverse=True)
            return

        if "from public.alert_rules" in sql_n and "enabled = true" in sql_n:
            org_id = params[0]
            self._rows = [
                dict(row)
                for row in self.store.alert_rules
                if str(row["org_id"]) == str(org_id) and row["enabled"]
            ]
            return

        if "update public.alert_rules" in sql_n:
            state, rule_id, org_id = params
            for row in self.store.alert_rules:
                if int(row["id"]) == int(rule_id) and str(row["org_id"]) == str(org_id):
                    row["state"] = _unwrap(state) or {}
                    row["updated_at"] = _now()
                    self.rowcount = 1
                    return
            return

        if "insert into public.alerts" in sql_n:
            org_id, rule_id, kind, title, body, payload, fingerprint = params
            exists = any(
                str(row["org_id"]) == str(org_id)
                and int(row["rule_id"]) == int(rule_id)
                and row["fingerprint"] == fingerprint
                for row in self.store.alerts
            )
            if exists:
                self._rows = []
                return
            alert = {
                "id": self.store.next_id("alerts"),
                "org_id": int(org_id),
                "rule_id": int(rule_id),
                "kind": kind,
                "title": title,
                "body": body,
                "payload": _unwrap(payload) or {},
                "fingerprint": fingerprint,
                "created_at": _now(),
                "read_at": None,
            }
            self.store.alerts.append(alert)
            self._rows = [{"id": alert["id"]}]
            self.rowcount = 1
            return

        if "from public.alerts a" in sql_n:
            org_id = params[0]
            rows = []
            for alert in self.store.alerts:
                if str(alert["org_id"]) != str(org_id):
                    continue
                item = dict(alert)
                rule = next(
                    (
                        rule
                        for rule in self.store.alert_rules
                        if int(rule["id"]) == int(alert["rule_id"])
                        and str(rule["org_id"]) == str(org_id)
                    ),
                    None,
                )
                item["rule_name"] = rule["name"] if rule else None
                rows.append(item)
            self._rows = sorted(rows, key=lambda row: int(row["id"]), reverse=True)
            return

        if "count(*) as unread" in sql_n:
            org_id = params[0]
            unread = sum(
                1
                for row in self.store.alerts
                if str(row["org_id"]) == str(org_id) and row["read_at"] is None
            )
            self._rows = [{"unread": unread}]
            return

        if "from public.tag_rules" in sql_n:
            org_id = params[0]
            self._rows = [
                dict(row)
                for row in self.store.tag_rules
                if str(row["org_id"]) == str(org_id)
            ]
            return

        if "from public.mentions m" in sql_n and "extra_text" in sql_n:
            org_id = params[0]
            rows = []
            for mention in self.store.mentions:
                if str(mention["org_id"]) != str(org_id):
                    continue
                extra = []
                for asset in self.store.media_assets:
                    if (
                        str(asset["org_id"]) == str(org_id)
                        and asset.get("mention_id") is not None
                        and int(asset["mention_id"]) == int(mention["id"])
                    ):
                        extra.extend(
                            str(finding.get("text") or "")
                            for finding in self.store.media_findings
                            if int(finding["asset_id"]) == int(asset["id"])
                            and finding.get("kind") in {"ocr", "transcript"}
                        )
                rows.append(
                    {
                        "id": mention["id"],
                        "body": mention.get("body"),
                        "sentiment_topic": mention.get("sentiment_topic"),
                        "extra_text": " ".join(part for part in extra if part),
                    }
                )
            self._rows = rows
            return

        if "from public.mention_tags" in sql_n and "insert into" not in sql_n:
            org_id = params[0]
            self._rows = [
                dict(row)
                for row in self.store.mention_tags
                if str(row["org_id"]) == str(org_id)
            ]
            return

        if "insert into public.mention_tags" in sql_n:
            org_id, mention_id, tag_id = params[:3]
            exists = any(
                str(row["org_id"]) == str(org_id)
                and int(row["mention_id"]) == int(mention_id)
                and int(row["tag_id"]) == int(tag_id)
                for row in self.store.mention_tags
            )
            if exists:
                self._rows = []
                self.rowcount = 0
                return
            row = {
                "id": self.store.next_id("mention_tags"),
                "org_id": org_id,
                "mention_id": mention_id,
                "tag_id": tag_id,
                "source": "rule",
                "removed": False,
            }
            self.store.mention_tags.append(row)
            self._rows = [row]
            self.rowcount = 1
            return

        if "from public.themes" in sql_n and "insert into" not in sql_n and "update public.themes" not in sql_n:
            org_id = params[0]
            rows = [
                dict(row)
                for row in self.store.themes
                if str(row["org_id"]) == str(org_id)
            ]
            if "canonical_key = %s or name = %s" in sql_n:
                canonical_key = params[1]
                name = params[2]
                rows = [
                    row
                    for row in rows
                    if row["canonical_key"] == canonical_key or row["name"] == name
                ]
            elif "canonical_key = %s" in sql_n:
                canonical_key = params[1]
                rows = [row for row in rows if row["canonical_key"] == canonical_key]
            elif "and name = %s" in sql_n:
                name = params[1]
                rows = [row for row in rows if row["name"] == name]
            if "merged_into_id is null" in sql_n:
                rows = [row for row in rows if row.get("merged_into_id") is None]
            if "where id = %s" in sql_n and "org_id = %s" in sql_n and len(params) >= 2:
                theme_id = params[0]
                org_id = params[1]
                rows = [
                    dict(row)
                    for row in self.store.themes
                    if int(row["id"]) == int(theme_id) and str(row["org_id"]) == str(org_id)
                ]
            for row in rows:
                row["mention_count"] = sum(
                    1
                    for item in self.store.mention_themes
                    if str(item["org_id"]) == str(row["org_id"])
                    and int(item["theme_id"]) == int(row["id"])
                )
            self._rows = rows
            return

        if "insert into public.themes" in sql_n:
            org_id, name, canonical_key, provider = params[:4]
            exists = any(
                str(row["org_id"]) == str(org_id)
                and row["canonical_key"] == canonical_key
                and row.get("merged_into_id") is None
                for row in self.store.themes
            )
            if exists:
                self._rows = []
                self.rowcount = 0
                return
            row = {
                "id": self.store.next_id("themes"),
                "org_id": org_id,
                "name": name,
                "canonical_key": canonical_key,
                "status": "pending",
                "provider": provider,
                "renamed": False,
                "merged_into_id": None,
            }
            self.store.themes.append(row)
            self._rows = [row]
            self.rowcount = 1
            return

        if "insert into public.mention_themes" in sql_n and "select org_id, mention_id" in sql_n:
            target_id, org_id, source_id = params[:3]
            for row in list(self.store.mention_themes):
                if str(row["org_id"]) == str(org_id) and int(row["theme_id"]) == int(source_id):
                    exists = any(
                        str(item["org_id"]) == str(org_id)
                        and int(item["mention_id"]) == int(row["mention_id"])
                        and int(item["theme_id"]) == int(target_id)
                        for item in self.store.mention_themes
                    )
                    if not exists:
                        self.store.mention_themes.append(
                            {
                                "id": self.store.next_id("mention_themes"),
                                "org_id": org_id,
                                "mention_id": row["mention_id"],
                                "theme_id": target_id,
                            }
                        )
            self.rowcount = 1
            return

        if "insert into public.mention_themes" in sql_n:
            org_id, mention_id, theme_id = params[:3]
            exists = any(
                str(row["org_id"]) == str(org_id)
                and int(row["mention_id"]) == int(mention_id)
                and int(row["theme_id"]) == int(theme_id)
                for row in self.store.mention_themes
            )
            if exists:
                self._rows = []
                self.rowcount = 0
                return
            row = {
                "id": self.store.next_id("mention_themes"),
                "org_id": org_id,
                "mention_id": mention_id,
                "theme_id": theme_id,
            }
            self.store.mention_themes.append(row)
            self._rows = [row]
            self.rowcount = 1
            return

        if "from public.mention_themes" in sql_n and "insert into" not in sql_n:
            org_id = params[0]
            rows = [
                dict(row)
                for row in self.store.mention_themes
                if str(row["org_id"]) == str(org_id)
            ]
            if "theme_id = %s" in sql_n and len(params) >= 2:
                theme_id = params[1]
                rows = [row for row in rows if int(row["theme_id"]) == int(theme_id)]
            self._rows = rows
            return

        if "delete from public.mention_themes" in sql_n:
            org_id, theme_id = params[:2]
            self.store.mention_themes = [
                row
                for row in self.store.mention_themes
                if not (
                    str(row["org_id"]) == str(org_id) and int(row["theme_id"]) == int(theme_id)
                )
            ]
            self.rowcount = 1
            return

        if "update public.themes" in sql_n:
            target_id, theme_id, org_id = params[:3]
            for row in self.store.themes:
                if int(row["id"]) == int(theme_id) and str(row["org_id"]) == str(org_id):
                    row["merged_into_id"] = target_id
            self.rowcount = 1
            return

        raise AssertionError(f"Unhandled e2e SQL: {sql_n} params={params}")

    def _update_asset(self, asset_id: Any, org_id: Any, *, status: str, error: str | None) -> int:
        for row in self.store.media_assets:
            if int(row["id"]) == int(asset_id) and str(row["org_id"]) == str(org_id):
                row["status"] = status
                row["error"] = error
                row["updated_at"] = _now()
                return 1
        return 0

    def _search_mentions(
        self,
        sql_n: str,
        params: tuple[Any, ...],
        *,
        count_only: bool = False,
    ) -> None:
        org_id = str(params[0])
        rows = [dict(row) for row in self.store.mentions if str(row["org_id"]) == org_id]
        sources = {int(row["id"]): row for row in self.store.sources}
        remaining = list(params[1:])
        if "websearch_to_tsquery" in sql_n:
            query_text = str(remaining.pop(0) or "").lower()
            remaining.pop(0)
            matched = []
            for row in rows:
                haystack = f"{row.get('author') or ''} {row.get('body') or ''}".lower()
                ocr_hit = any(
                    query_text in str(finding.get("text") or "").lower()
                    for asset in self.store.media_assets
                    if asset.get("mention_id") == row["id"]
                    for finding in self.store.media_findings
                    if int(finding["asset_id"]) == int(asset["id"])
                    and finding.get("kind") in {"ocr", "transcript"}
                )
                if query_text in haystack or ocr_hit:
                    matched.append(row)
            rows = matched
        if "m.published_at >=" in sql_n and remaining:
            remaining.pop(0)
        if "m.published_at <" in sql_n and remaining:
            remaining.pop(0)
        if "s.type = %s" in sql_n:
            source_type = str(remaining.pop(0))
            rows = [
                row
                for row in rows
                if (sources.get(int(row["source_id"])) or {}).get("type") == source_type
            ]
        if "m.item_type = %s" in sql_n:
            item_type = str(remaining.pop(0))
            rows = [row for row in rows if row.get("item_type") == item_type]
        if "mt.tag_id = %s" in sql_n:
            tag_id = int(remaining.pop(0))
            tagged_ids = {
                int(item["mention_id"])
                for item in self.store.mention_tags
                if str(item["org_id"]) == org_id
                and int(item["tag_id"]) == tag_id
                and not item.get("removed")
            }
            rows = [row for row in rows if int(row["id"]) in tagged_ids]
        for row in rows:
            source = sources.get(int(row["source_id"]))
            row["source"] = source["type"] if source else None
            row.setdefault("item_type", "comment")
            row.setdefault("media_links", [])
            row.setdefault("author_url", None)
        if count_only:
            self._rows = [{"total": len(rows)}]
            return
        limit = int(params[-2])
        offset = int(params[-1])
        rows = sorted(rows, key=lambda row: int(row["id"]), reverse=True)
        self._rows = rows[offset : offset + limit]

    def _cohort_mentions(self, sql_n: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
        org_id = str(params[0])
        remaining = list(params[1:])
        rows = [dict(row) for row in self.store.mentions if str(row["org_id"]) == org_id]
        sources = {int(row["id"]): row for row in self.store.sources}
        if "mt.tag_id = %s" in sql_n:
            tag_id = int(remaining.pop(0))
            tag_type = str(remaining.pop(0))
            tagged_ids = {
                int(item["mention_id"])
                for item in self.store.mention_tags
                if str(item["org_id"]) == org_id
                and int(item["tag_id"]) == tag_id
                and not item.get("removed")
            }
            tag = next(
                (
                    item
                    for item in self.store.tags
                    if int(item["id"]) == tag_id and str(item["org_id"]) == org_id
                ),
                None,
            )
            if tag is None or str(tag.get("type")) != tag_type:
                return []
            rows = [row for row in rows if int(row["id"]) in tagged_ids]
        elif "s.type = %s" in sql_n:
            source_type = str(remaining.pop(0))
            rows = [
                row
                for row in rows
                if (sources.get(int(row["source_id"])) or {}).get("type") == source_type
            ]
        if "m.published_at >=" in sql_n and remaining:
            remaining.pop(0)
        if "m.published_at <" in sql_n and remaining:
            remaining.pop(0)
        return rows

    def _find_matches(self, tsquery: str, mention_org: str, finding_org: str) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        sources = {int(row["id"]): row for row in self.store.sources}
        mentions = {int(row["id"]): row for row in self.store.mentions}
        for mention in self.store.mentions:
            if str(mention["org_id"]) != mention_org:
                continue
            if _matches_tsquery(str(mention.get("body") or ""), tsquery):
                source = sources.get(int(mention["source_id"]))
                rows.append(
                    {
                        "matched_in": "mention",
                        "mention_id": mention["id"],
                        "asset_id": None,
                        "author": mention.get("author"),
                        "text": mention.get("body"),
                        "published_at": mention.get("published_at"),
                        "source_type": source["type"] if source else None,
                    }
                )
        assets = {int(row["id"]): row for row in self.store.media_assets}
        for finding in self.store.media_findings:
            if str(finding["org_id"]) != finding_org:
                continue
            if finding.get("kind") not in {"ocr", "transcript"}:
                continue
            if not _matches_tsquery(str(finding.get("text") or ""), tsquery):
                continue
            asset = assets.get(int(finding["asset_id"]))
            if asset is None or str(asset["org_id"]) != finding_org:
                continue
            mention = mentions.get(int(asset["mention_id"])) if asset.get("mention_id") else None
            source = sources.get(int(mention["source_id"])) if mention else None
            rows.append(
                {
                    "matched_in": finding["kind"],
                    "mention_id": asset.get("mention_id"),
                    "asset_id": asset["id"],
                    "author": mention.get("author") if mention else None,
                    "text": finding.get("text"),
                    "published_at": (mention or {}).get("published_at") or asset.get("created_at"),
                    "source_type": source["type"] if source else None,
                }
            )
        return rows

    def fetchall(self) -> list[dict[str, Any]]:
        return list(self._rows)

    def fetchone(self) -> dict[str, Any] | None:
        return self._rows[0] if self._rows else None

    def __enter__(self) -> "FakeCursor":
        return self

    def __exit__(self, *args: object) -> None:
        return None


class FakeConnection:
    def __init__(self, store: E2EStore) -> None:
        self.store = store

    def cursor(self) -> FakeCursor:
        return FakeCursor(self.store)

    def commit(self) -> None:
        return None

    def rollback(self) -> None:
        return None

    def __enter__(self) -> "FakeConnection":
        return self

    def __exit__(self, *args: object) -> None:
        return None


CONNECTION_TARGETS = (
    "app.media.get_connection",
    "app.media_analysis.get_connection",
    "app.listening.get_connection",
    "app.mentions.get_connection",
    "app.sentiment_store.get_connection",
    "app.alerts.get_connection",
    "app.reputation.get_connection",
    "app.media_ingest.get_connection",
    "app.media_logos.get_connection",
    "app.tags.get_connection",
    "app.theme_store.get_connection",
    "app.cohorts.get_connection",
)
