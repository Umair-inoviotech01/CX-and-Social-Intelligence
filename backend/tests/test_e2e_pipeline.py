from fastapi.testclient import TestClient

from app.auth import AuthUser
from app.main import app
from app.media_analysis import analyze_media_asset
from tests.e2e_fakes import CONNECTION_TARGETS, E2EStore, FakeConnection
from worker import handle_job

client = TestClient(app)

USERS = {
    "org1-admin": AuthUser(id="user-1", email="admin@example.com"),
    "org1-agent": AuthUser(id="agent-1", email="agent@example.com"),
    "org1-viewer": AuthUser(id="viewer-1", email="viewer@example.com"),
    "org2-admin": AuthUser(id="user-2", email="other@example.com"),
}

MEMBERSHIPS = {
    ("user-1", "1"): "admin",
    ("agent-1", "1"): "agent",
    ("viewer-1", "1"): "viewer",
    ("user-2", "2"): "admin",
}


class FakeAnalyzer:
    provider = "fake"
    keyframes: list = []

    def analyze(self, asset):
        return [
            {
                "kind": "transcript",
                "text": "A table for two please.",
                "confidence": 0.91,
                "start_sec": 0.0,
                "end_sec": 1.4,
                "provider": self.provider,
            }
        ]


def _headers(token: str, org_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "X-Org-Id": org_id}


def _install(monkeypatch, store: E2EStore) -> None:
    monkeypatch.setenv("SENTIMENT_PROVIDER", "mock")
    monkeypatch.setenv("THEME_PROVIDER", "mock")
    monkeypatch.setattr(
        "app.auth.verify_access_token",
        lambda token: USERS[token],
    )
    monkeypatch.setattr(
        "app.auth.get_membership",
        lambda user_id, org_id: (
            {"user_id": user_id, "org_id": org_id, "role": MEMBERSHIPS[(user_id, str(org_id))]}
            if (user_id, str(org_id)) in MEMBERSHIPS
            else None
        ),
    )
    monkeypatch.setattr("app.main.audit", lambda *args, **kwargs: None)
    monkeypatch.setattr("app.media.upload_media_object", lambda **kwargs: None)
    monkeypatch.setattr("app.media.delete_media_object", lambda **kwargs: None)
    monkeypatch.setattr(
        "app.media.create_signed_url",
        lambda path: f"https://signed.example/{path}",
    )
    monkeypatch.setattr("app.media_analysis.get_media_analyzer", lambda: FakeAnalyzer())
    monkeypatch.setattr("app.media_analysis.delete_media_object", lambda **kwargs: None)
    monkeypatch.setattr("app.media_analysis.upload_media_object", lambda **kwargs: None)

    def fake_connection():
        return FakeConnection(store)

    for target in CONNECTION_TARGETS:
        monkeypatch.setattr(target, fake_connection)


def test_media_transcript_query_sentiment_alert_pipeline(monkeypatch) -> None:
    store = E2EStore()
    _install(monkeypatch, store)
    headers = _headers("org1-admin", "1")

    saved = client.post(
        "/listening-queries",
        headers=headers,
        json={"name": "Table for two", "query_text": '"table for two"'},
    )
    assert saved.status_code == 200
    query_id = saved.json()["id"]
    assert saved.json()["match_count"] == 0

    rule = client.post(
        "/alert-rules",
        headers=headers,
        json={
            "name": "New table matches",
            "kind": "new_matches",
            "query_id": query_id,
            "min_count": 1,
        },
    )
    assert rule.status_code == 200

    uploaded = client.post(
        "/media",
        headers=headers,
        data={"type": "audio", "mention_id": "10"},
        files={"file": ("table.wav", b"RIFF-fake-audio", "audio/wav")},
    )
    assert uploaded.status_code == 200
    asset = uploaded.json()
    assert asset["status"] == "queued"
    assert asset["org_id"] == 1
    assert store.jobs

    analyzed = analyze_media_asset(org_id="1", asset_id=int(asset["id"]))
    assert analyzed["status"] == "ready"

    detail = client.get(f"/media/{asset['id']}", headers=headers)
    assert detail.status_code == 200
    findings = detail.json()["findings"]
    assert findings[0]["kind"] == "transcript"
    assert "table for two" in findings[0]["text"].lower()

    matches = client.get(f"/listening-queries/{query_id}/matches", headers=headers)
    assert matches.status_code == 200
    match_rows = matches.json()["matches"]
    assert any(row["matched_in"] == "transcript" and row["asset_id"] == asset["id"] for row in match_rows)

    mentions = client.get("/mentions", headers=headers)
    assert mentions.status_code == 200
    mention = next(row for row in mentions.json()["mentions"] if row["id"] == 10)
    assert mention["sentiment_label"] == "negative"
    assert mention["sentiment_provider"] == "mock"
    assert mention["sentiment_topic"]

    evaluated = client.post("/alerts/evaluate", headers=headers)
    assert evaluated.status_code == 200
    assert evaluated.json()["created"] >= 1

    alerts = client.get("/alerts", headers=headers)
    assert alerts.status_code == 200
    kinds = {row["kind"] for row in alerts.json()["alerts"]}
    assert "new_matches" in kinds

    again = client.post("/alerts/evaluate", headers=headers)
    assert again.status_code == 200
    assert again.json()["created"] == 0
    assert len(client.get("/alerts", headers=headers).json()["alerts"]) == len(alerts.json()["alerts"])

    reputation = client.get("/sentiment/reputation", headers=headers)
    assert reputation.status_code == 200
    body = reputation.json()
    assert body["negative"] >= 1
    assert body["formula"]["negative_share"] == "negative / (positive + neutral + negative)"


def test_sync_media_search_sentiment_alert_pipeline(monkeypatch) -> None:
    store = E2EStore()
    store.sources.append(
        {
            "id": 3,
            "org_id": 1,
            "type": "hackernews",
            "query": "espresso",
            "cursor": None,
        }
    )
    _install(monkeypatch, store)
    headers = _headers("org1-admin", "1")

    class FakeConnector:
        def fetch(self, query, cursor):
            return [
                {
                    "external_id": "hn-77",
                    "source": "hackernews",
                    "item_type": "post",
                    "author": "ada",
                    "author_url": "https://news.ycombinator.com/user?id=ada",
                    "body": "Loved the espresso photo",
                    "published_at": "2026-12-31T12:00:00Z",
                    "url": "https://news.ycombinator.com/item?id=77",
                    "media_links": ["https://cdn.example.com/cup.jpg"],
                }
            ], '{"seen":["hn-77"]}'

    monkeypatch.setattr("worker.get_connector", lambda source_type: FakeConnector())
    monkeypatch.setattr(
        "app.media_ingest.assert_public_http_url",
        lambda url, allowed_hosts=None: url,
    )
    monkeypatch.setattr(
        "app.media_ingest._download",
        lambda url, allowed_hosts: (b"fake-image", "image/jpeg", "image", ".jpg"),
    )

    saved = client.post(
        "/listening-queries",
        headers=headers,
        json={"name": "Table photo", "query_text": '"table for two"'},
    )
    assert saved.status_code == 200
    query_id = saved.json()["id"]
    rule = client.post(
        "/alert-rules",
        headers=headers,
        json={
            "name": "Photo matches",
            "kind": "new_matches",
            "query_id": query_id,
            "min_count": 1,
        },
    )
    assert rule.status_code == 200

    handle_job(
        FakeConnection(store),
        {"message": {"org_id": "1", "source_id": 3, "sync_run_id": 1}},
    )
    mention = next(row for row in store.mentions if row["external_id"] == "hn-77")
    assert mention["item_type"] == "post"
    assert mention["media_links"] == ["https://cdn.example.com/cup.jpg"]
    assert store.media_assets
    asset = store.media_assets[0]
    assert asset["mention_id"] == mention["id"]
    assert asset["source_url"] == "https://cdn.example.com/cup.jpg"

    handle_job(
        FakeConnection(store),
        {"message": {"org_id": "1", "source_id": 3, "sync_run_id": 2}},
    )
    assert sum(1 for row in store.mentions if row["external_id"] == "hn-77") == 1

    analyzed = analyze_media_asset(org_id="1", asset_id=int(asset["id"]))
    assert analyzed["status"] == "ready"

    searched = client.get("/mentions?q=table%20for%20two&source=hackernews&type=post", headers=headers)
    assert searched.status_code == 200
    found = searched.json()["mentions"]
    assert any(row["id"] == mention["id"] for row in found)
    assert found[0]["sentiment_label"]
    assert found[0]["sentiment_provider"] == "mock"

    matches = client.get(f"/listening-queries/{query_id}/matches", headers=headers)
    assert any(
        row["matched_in"] == "transcript" and row["asset_id"] == asset["id"]
        for row in matches.json()["matches"]
    )

    evaluated = client.post("/alerts/evaluate", headers=headers)
    assert evaluated.status_code == 200
    assert evaluated.json()["created"] >= 1

    alerts = client.get("/alerts", headers=headers)
    assert alerts.status_code == 200
    assert any(row["kind"] == "new_matches" for row in alerts.json()["alerts"])


def test_roles_for_pipeline_writes(monkeypatch) -> None:
    store = E2EStore()
    _install(monkeypatch, store)
    viewer = _headers("org1-viewer", "1")
    agent = _headers("org1-agent", "1")

    assert client.get("/media", headers=viewer).status_code == 200
    assert client.get("/listening-queries", headers=viewer).status_code == 200
    assert client.get("/alerts", headers=viewer).status_code == 200
    assert client.get("/sentiment/reputation", headers=viewer).status_code == 200

    denied_upload = client.post(
        "/media",
        headers=viewer,
        data={"type": "audio"},
        files={"file": ("table.wav", b"RIFF-fake-audio", "audio/wav")},
    )
    denied_query = client.post(
        "/listening-queries",
        headers=viewer,
        json={"name": "Nope", "query_text": "coffee"},
    )
    denied_rule = client.post(
        "/alert-rules",
        headers=viewer,
        json={"name": "Nope", "kind": "volume_spike", "min_count": 5},
    )
    denied_eval = client.post("/alerts/evaluate", headers=viewer)
    denied_sentiment = client.post(
        "/mentions/10/sentiment",
        headers=viewer,
        json={"label": "positive"},
    )
    assert denied_upload.status_code == 403
    assert denied_query.status_code == 403
    assert denied_rule.status_code == 403
    assert denied_eval.status_code == 403
    assert denied_sentiment.status_code == 403

    allowed_query = client.post(
        "/listening-queries",
        headers=agent,
        json={"name": "Agent query", "query_text": "table"},
    )
    allowed_rule = client.post(
        "/alert-rules",
        headers=agent,
        json={"name": "Agent spike", "kind": "volume_spike", "min_count": 5, "threshold": 1},
    )
    assert allowed_query.status_code == 200
    assert allowed_rule.status_code == 200


def test_organization_isolation_across_pipeline(monkeypatch) -> None:
    store = E2EStore()
    _install(monkeypatch, store)
    org1 = _headers("org1-admin", "1")
    org2 = _headers("org2-admin", "2")

    saved = client.post(
        "/listening-queries",
        headers=org1,
        json={"name": "Table for two", "query_text": '"table for two"'},
    )
    query_id = saved.json()["id"]
    uploaded = client.post(
        "/media",
        headers=org1,
        data={"type": "audio", "mention_id": "10"},
        files={"file": ("table.wav", b"RIFF-fake-audio", "audio/wav")},
    )
    asset_id = uploaded.json()["id"]
    analyze_media_asset(org_id="1", asset_id=int(asset_id))
    client.post(
        "/alert-rules",
        headers=org1,
        json={"name": "Org1 matches", "kind": "new_matches", "query_id": query_id},
    )
    client.post("/alerts/evaluate", headers=org1)

    assert client.get("/media", headers=org2).json()["assets"] == []
    assert client.get(f"/media/{asset_id}", headers=org2).status_code == 404
    assert client.get("/listening-queries", headers=org2).json()["queries"] == []
    assert client.get(f"/listening-queries/{query_id}/matches", headers=org2).status_code == 404
    assert client.get("/alerts", headers=org2).json()["alerts"] == []
    assert client.get("/alert-rules", headers=org2).json()["rules"] == []
    org2_mentions = client.get("/mentions", headers=org2).json()["mentions"]
    assert all(row["org_id"] == 2 for row in org2_mentions)
    assert all(row["id"] != 10 for row in org2_mentions)

    crossed = client.get("/media", headers=_headers("org1-admin", "2"))
    assert crossed.status_code == 403
    missing_member = client.get("/alerts", headers=_headers("org2-admin", "1"))
    assert missing_member.status_code == 403
