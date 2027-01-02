from fastapi.testclient import TestClient

from app.auth import AuthUser
from app.main import app
from tests.e2e_fakes import CONNECTION_TARGETS, E2EStore, FakeConnection

client = TestClient(app)

USERS = {
    "org1-admin": AuthUser(id="user-1", email="admin@example.com"),
    "org1-manager": AuthUser(id="manager-1", email="manager@example.com"),
    "org1-agent": AuthUser(id="agent-1", email="agent@example.com"),
    "org1-viewer": AuthUser(id="viewer-1", email="viewer@example.com"),
    "org2-admin": AuthUser(id="user-2", email="other@example.com"),
}

MEMBERSHIPS = {
    ("user-1", "1"): "admin",
    ("manager-1", "1"): "manager",
    ("agent-1", "1"): "agent",
    ("viewer-1", "1"): "viewer",
    ("user-2", "2"): "admin",
}


def _headers(token: str, org_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}", "X-Org-Id": org_id}


def _install(monkeypatch, store: E2EStore) -> None:
    monkeypatch.setenv("SENTIMENT_PROVIDER", "mock")
    monkeypatch.setenv("THEME_PROVIDER", "mock")
    monkeypatch.setattr("app.auth.verify_access_token", lambda token: USERS[token])
    monkeypatch.setattr(
        "app.auth.get_membership",
        lambda user_id, org_id: (
            {"user_id": user_id, "org_id": org_id, "role": MEMBERSHIPS[(user_id, str(org_id))]}
            if (user_id, str(org_id)) in MEMBERSHIPS
            else None
        ),
    )

    def fake_connection():
        return FakeConnection(store)

    for target in CONNECTION_TARGETS:
        monkeypatch.setattr(target, fake_connection)


def _seed_compare_store() -> E2EStore:
    store = E2EStore()
    store.sources.append({"id": 3, "org_id": 1, "type": "hackernews", "query": "coffee"})
    store.tags.extend(
        [
            {"id": 1, "org_id": 1, "name": "Sample brand", "type": "brand"},
            {"id": 2, "org_id": 1, "name": "Sample competitor", "type": "competitor"},
            {"id": 3, "org_id": 1, "name": "Sample product", "type": "product"},
            {"id": 4, "org_id": 1, "name": "Sample location", "type": "location"},
            {"id": 5, "org_id": 1, "name": "=CmdProduct", "type": "product"},
            {"id": 9, "org_id": 2, "name": "Other brand", "type": "brand"},
        ]
    )
    store.mentions[0]["url"] = "https://youtube.example/watch?v=10"
    store.mentions[0]["sentiment_label"] = "negative"
    store.mentions[0]["sentiment_provider"] = "mock"
    store.mentions.append(
        {
            "id": 11,
            "org_id": 1,
            "source_id": 3,
            "external_id": "hn-11",
            "author": "ada",
            "body": "Loved the espresso",
            "published_at": "2026-12-31T13:00:00Z",
            "url": "https://news.ycombinator.com/item?id=11",
            "sentiment_label": "positive",
            "sentiment_score": 0.8,
            "sentiment_topic": "taste",
            "sentiment_provider": "mock",
            "sentiment_corrected": False,
        }
    )
    store.mention_tags.extend(
        [
            {"id": 1, "org_id": 1, "mention_id": 10, "tag_id": 1, "source": "rule", "removed": False},
            {"id": 2, "org_id": 1, "mention_id": 10, "tag_id": 3, "source": "rule", "removed": False},
            {"id": 3, "org_id": 1, "mention_id": 10, "tag_id": 4, "source": "rule", "removed": False},
            {"id": 4, "org_id": 1, "mention_id": 11, "tag_id": 2, "source": "rule", "removed": False},
            {"id": 5, "org_id": 1, "mention_id": 11, "tag_id": 5, "source": "rule", "removed": False},
        ]
    )
    store.themes.append(
        {
            "id": 1,
            "org_id": 1,
            "name": "=Wait",
            "canonical_key": "wait",
            "status": "approved",
            "merged_into_id": None,
        }
    )
    store.mention_themes.append(
        {"id": 1, "org_id": 1, "mention_id": 10, "theme_id": 1}
    )
    return store


def test_e2e_compare_tabs_mentions_and_csv(monkeypatch) -> None:
    store = _seed_compare_store()
    _install(monkeypatch, store)
    headers = _headers("org1-admin", "1")

    options = client.get("/cohorts/options", headers=headers)
    assert options.status_code == 200
    body = options.json()
    assert body["org_id"] == "1"
    assert "youtube" in body["sources"]
    assert "hackernews" in body["sources"]
    assert body["sample"] is True
    assert body["mock_sentiment"] is True

    competitive = client.post(
        "/cohorts/compare",
        headers=headers,
        json={
            "cohorts": [
                {"kind": "brand", "tag_id": 1},
                {"kind": "competitor", "tag_id": 2},
            ]
        },
    )
    assert competitive.status_code == 200
    payload = competitive.json()
    assert payload["compared_volume"] == 2
    assert payload["sample"] is True
    assert payload["mock_sentiment"] is True
    brand, competitor = payload["cohorts"]
    assert brand["volume"] == 1
    assert brand["source_mentions"][0]["url"] == "https://youtube.example/watch?v=10"
    assert competitor["source_mentions"][0]["source"] == "hackernews"
    assert brand["mentions_filter"]["tag_id"] == 1

    product = client.post(
        "/cohorts/compare",
        headers=headers,
        json={
            "cohorts": [
                {"kind": "product", "tag_id": 3},
                {"kind": "product", "tag_id": 5},
            ]
        },
    )
    assert product.status_code == 200
    assert product.json()["cohorts"][0]["kind"] == "product"

    location = client.post(
        "/cohorts/compare",
        headers=headers,
        json={
            "cohorts": [
                {"kind": "location", "tag_id": 4},
                {"kind": "source", "source": "youtube"},
            ]
        },
    )
    assert location.status_code == 200
    assert location.json()["cohorts"][0]["volume"] == 1

    consumer = client.post(
        "/cohorts/compare",
        headers=headers,
        json={
            "cohorts": [
                {"kind": "source", "source": "youtube"},
                {"kind": "source", "source": "hackernews"},
            ]
        },
    )
    assert consumer.status_code == 200
    youtube, hackernews = consumer.json()["cohorts"]
    assert youtube["volume"] == 1
    assert hackernews["volume"] == 1
    assert youtube["share_of_voice"] == 0.5

    linked = client.get("/mentions?tag_id=1", headers=headers)
    assert linked.status_code == 200
    assert [row["id"] for row in linked.json()["mentions"]] == [10]

    exported = client.post(
        "/cohorts/compare.csv",
        headers=headers,
        json={
            "cohorts": [
                {"kind": "product", "tag_id": 3},
                {"kind": "product", "tag_id": 5},
            ]
        },
    )
    assert exported.status_code == 200
    csv_text = exported.text
    assert "row_type,cohort,kind" in csv_text
    assert "'=CmdProduct" in csv_text
    assert "mock_sentiment" in csv_text.splitlines()[0]


def test_e2e_compare_roles(monkeypatch) -> None:
    store = _seed_compare_store()
    _install(monkeypatch, store)
    body = {
        "cohorts": [
            {"kind": "brand", "tag_id": 1},
            {"kind": "competitor", "tag_id": 2},
        ]
    }
    for token in ("org1-admin", "org1-manager", "org1-agent", "org1-viewer"):
        headers = _headers(token, "1")
        compared = client.post("/cohorts/compare", headers=headers, json=body)
        exported = client.post("/cohorts/compare.csv", headers=headers, json=body)
        options = client.get("/cohorts/options", headers=headers)
        assert compared.status_code == 200
        assert exported.status_code == 200
        assert options.status_code == 200
    assert client.post("/cohorts/compare", json=body).status_code == 401
    assert client.post("/cohorts/compare.csv", json=body).status_code == 401


def test_e2e_compare_organization_isolation(monkeypatch) -> None:
    store = _seed_compare_store()
    _install(monkeypatch, store)
    org1 = _headers("org1-admin", "1")
    org2 = _headers("org2-admin", "2")

    org2_options = client.get("/cohorts/options", headers=org2)
    assert org2_options.status_code == 200
    assert org2_options.json()["tags"]["brand"] == [
        {"id": 9, "name": "Other brand", "type": "brand"}
    ]
    stolen = client.post(
        "/cohorts/compare",
        headers=org2,
        json={
            "cohorts": [
                {"kind": "brand", "tag_id": 1},
                {"kind": "source", "source": "youtube"},
            ]
        },
    )
    assert stolen.status_code == 404

    crossed = client.post(
        "/cohorts/compare",
        headers=_headers("org1-admin", "2"),
        json={
            "cohorts": [
                {"kind": "source", "source": "youtube"},
                {"kind": "source", "source": "hackernews"},
            ]
        },
    )
    assert crossed.status_code == 403

    org2_compare = client.post(
        "/cohorts/compare",
        headers=org2,
        json={
            "cohorts": [
                {"kind": "brand", "tag_id": 9},
                {"kind": "source", "source": "youtube"},
            ]
        },
    )
    assert org2_compare.status_code == 200
    assert org2_compare.json()["org_id"] == "2"
    assert all(
        mention["id"] != 10
        for cohort in org2_compare.json()["cohorts"]
        for mention in cohort.get("source_mentions") or []
    )
    org2_mentions = client.get("/mentions?tag_id=1", headers=org2)
    assert org2_mentions.status_code == 200
    assert org2_mentions.json()["mentions"] == []
    org1_csv = client.post(
        "/cohorts/compare.csv",
        headers=org1,
        json={
            "cohorts": [
                {"kind": "brand", "tag_id": 1},
                {"kind": "competitor", "tag_id": 2},
            ]
        },
    )
    assert org1_csv.status_code == 200
    assert "Org two mention" not in org1_csv.text
