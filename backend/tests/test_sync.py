from fastapi.testclient import TestClient

from app.auth import AuthUser
from app.main import app

client = TestClient(app)
AUTH_HEADERS = {"Authorization": "Bearer valid", "X-Org-Id": "1"}


def _auth(monkeypatch, role: str = "admin") -> None:
    monkeypatch.setattr(
        "app.auth.verify_access_token",
        lambda token: AuthUser(id="user-1", email="user@example.com"),
    )
    monkeypatch.setattr(
        "app.auth.get_membership",
        lambda user_id, org_id: {"user_id": user_id, "org_id": org_id, "role": role},
    )
    monkeypatch.setattr("app.main.audit", lambda *args, **kwargs: None)


def test_create_source_requires_admin_or_manager(monkeypatch) -> None:
    _auth(monkeypatch, role="viewer")
    response = client.post(
        "/sources",
        headers=AUTH_HEADERS,
        json={"type": "youtube", "query": "brand"},
    )
    assert response.status_code == 403


def test_create_source_rejects_unknown_type(monkeypatch) -> None:
    _auth(monkeypatch, role="admin")
    response = client.post(
        "/sources",
        headers=AUTH_HEADERS,
        json={"type": "twitter", "query": "brand"},
    )
    assert response.status_code == 400
    assert "unsupported source type" in response.json()["detail"]


def test_create_source_scopes_insert_by_org_id(monkeypatch) -> None:
    _auth(monkeypatch, role="manager")
    created = {}

    def fake_create_source(*, org_id, source_type, query):
        created["org_id"] = org_id
        created["type"] = source_type
        created["query"] = query
        return {
            "id": 10,
            "org_id": org_id,
            "type": source_type,
            "query": query,
            "cursor": None,
        }

    monkeypatch.setattr("app.main.create_source", fake_create_source)
    response = client.post(
        "/sources",
        headers=AUTH_HEADERS,
        json={"type": "youtube", "query": "brand"},
    )
    assert response.status_code == 200
    assert created == {"org_id": "1", "type": "youtube", "query": "brand"}
    assert response.json()["id"] == 10


def test_create_youtube_source_scopes_insert_by_org_id(monkeypatch) -> None:
    _auth(monkeypatch, role="admin")
    created = {}

    def fake_create_source(*, org_id, source_type, query):
        created["org_id"] = org_id
        created["type"] = source_type
        created["query"] = query
        return {
            "id": 11,
            "org_id": org_id,
            "type": source_type,
            "query": query,
            "cursor": None,
        }

    monkeypatch.setattr("app.main.create_source", fake_create_source)
    response = client.post(
        "/sources",
        headers=AUTH_HEADERS,
        json={"type": "youtube", "query": "coffee shop"},
    )
    assert response.status_code == 200
    assert created == {"org_id": "1", "type": "youtube", "query": "coffee shop"}
    assert "youtube_api_key" not in response.text.lower()


def test_sync_rejects_agent_role(monkeypatch) -> None:
    _auth(monkeypatch, role="agent")
    response = client.post("/sources/10/sync", headers=AUTH_HEADERS)
    assert response.status_code == 403


def test_sync_enqueues_job_for_org_source(monkeypatch) -> None:
    _auth(monkeypatch, role="admin")
    called = {}

    def fake_start_sync(*, org_id, source_id):
        called["org_id"] = org_id
        called["source_id"] = source_id
        return {
            "id": 99,
            "org_id": org_id,
            "source_id": source_id,
            "status": "queued",
            "msg_id": 7,
        }

    monkeypatch.setattr("app.main.start_sync", fake_start_sync)
    response = client.post("/sources/10/sync", headers=AUTH_HEADERS)
    assert response.status_code == 200
    assert called == {"org_id": "1", "source_id": 10}
    assert response.json()["status"] == "queued"


def test_sync_health_requires_membership(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.auth.verify_access_token",
        lambda token: AuthUser(id="user-1", email="user@example.com"),
    )
    monkeypatch.setattr("app.auth.get_membership", lambda user_id, org_id: None)
    response = client.get("/sync/health", headers=AUTH_HEADERS)
    assert response.status_code == 403


def test_sync_health_returns_org_scoped_status(monkeypatch) -> None:
    _auth(monkeypatch, role="viewer")
    monkeypatch.setattr(
        "app.main.sync_health",
        lambda org_id: {
            "org_id": org_id,
            "status": "ok",
            "counts": {"queued": 0, "running": 0, "succeeded": 1, "failed": 0},
            "sources": [],
        },
    )
    response = client.get("/sync/health", headers=AUTH_HEADERS)
    assert response.status_code == 200
    payload = response.json()
    assert payload["org_id"] == "1"
    assert payload["status"] == "ok"
