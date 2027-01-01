from fastapi.testclient import TestClient

from app.auth import AuthUser
from app.listening import find_matches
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


def test_preview_rejects_invalid_query(monkeypatch) -> None:
    _auth(monkeypatch, role="viewer")
    response = client.post(
        "/listening-queries/preview",
        headers=AUTH_HEADERS,
        json={"query_text": "coffee; drop table mentions"},
    )
    assert response.status_code == 400


def test_viewer_cannot_save_query(monkeypatch) -> None:
    _auth(monkeypatch, role="viewer")
    response = client.post(
        "/listening-queries",
        headers=AUTH_HEADERS,
        json={"name": "Coffee", "query_text": "coffee"},
    )
    assert response.status_code == 403


def test_save_query_is_org_scoped_and_audited(monkeypatch) -> None:
    _auth(monkeypatch, role="agent")
    captured = {}
    audited = {}

    def fake_save_listening_query(**kwargs):
        captured.update(kwargs)
        return {
            "id": 4,
            "org_id": kwargs["org_id"],
            "name": kwargs["name"],
            "query_text": kwargs["query_text"],
            "tsquery": "'coffee'",
            "match_count": 2,
        }

    def fake_audit(org_id, user_id, action, target):
        audited.update({"org_id": org_id, "action": action, "target": target})

    monkeypatch.setattr("app.main.save_listening_query", fake_save_listening_query)
    monkeypatch.setattr("app.main.audit", fake_audit)
    response = client.post(
        "/listening-queries",
        headers=AUTH_HEADERS,
        json={"name": "Coffee", "query_text": "coffee"},
    )
    assert response.status_code == 200
    assert captured["org_id"] == "1"
    assert audited["action"] == "listening_query.saved"
    assert "sb_secret" not in response.text.lower()


def test_find_matches_binds_tsquery_and_filters_org_id(monkeypatch) -> None:
    executed: list[tuple[str, tuple]] = []

    class FakeCursor:
        def execute(self, sql, params):
            executed.append((sql, params))

        def fetchall(self):
            return []

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

    class FakeConn:
        def cursor(self):
            return FakeCursor()

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

    monkeypatch.setattr("app.listening.get_connection", lambda: FakeConn())
    find_matches(org_id="1", tsquery="'coffee' & 'shop'")
    sql, params = executed[0]
    normalized = " ".join(sql.split()).lower()
    assert "to_tsquery('english', %s)" in normalized
    assert "m.org_id = %s" in normalized
    assert "f.org_id = %s" in normalized
    assert "'coffee' & 'shop'" not in sql
    assert params[0] == "'coffee' & 'shop'"
    assert params[1] == "1"
    assert params[2] == "1"
