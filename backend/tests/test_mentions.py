from fastapi.testclient import TestClient

from app.auth import AuthUser
from app.main import app
from app.mentions import search_mentions

client = TestClient(app)
AUTH_HEADERS = {"Authorization": "Bearer valid", "X-Org-Id": "1"}


def _auth(monkeypatch, role: str = "viewer") -> None:
    monkeypatch.setattr(
        "app.auth.verify_access_token",
        lambda token: AuthUser(id="user-1", email="user@example.com"),
    )
    monkeypatch.setattr(
        "app.auth.get_membership",
        lambda user_id, org_id: {"user_id": user_id, "org_id": org_id, "role": role},
    )


def test_mentions_requires_auth() -> None:
    response = client.get("/mentions")
    assert response.status_code == 401


def test_mentions_requires_org_header(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.auth.verify_access_token",
        lambda token: AuthUser(id="user-1", email="user@example.com"),
    )
    response = client.get("/mentions", headers={"Authorization": "Bearer valid"})
    assert response.status_code == 400


def test_mentions_passes_search_params(monkeypatch) -> None:
    _auth(monkeypatch)
    captured = {}

    def fake_search_mentions(**kwargs):
        captured.update(kwargs)
        return {
            "org_id": kwargs["org_id"],
            "q": kwargs["q"],
            "from": kwargs["date_from"],
            "to": kwargs["date_to"],
            "page": kwargs["page"],
            "page_size": 20,
            "total": 1,
            "mentions": [{"id": 1, "body": "The dashboard is fast and easy to use."}],
        }

    monkeypatch.setattr("app.main.search_mentions", fake_search_mentions)
    response = client.get(
        "/mentions?q=dashboard&from=2026-01-01&to=2026-01-31&page=2",
        headers=AUTH_HEADERS,
    )
    assert response.status_code == 200
    assert captured == {
        "org_id": "1",
        "q": "dashboard",
        "date_from": "2026-01-01",
        "date_to": "2026-01-31",
        "page": 2,
        "source": None,
        "item_type": None,
        "tag_id": None,
    }
    assert response.json()["mentions"][0]["body"].startswith("The dashboard")


def test_search_mentions_sql_uses_websearch_and_org_id(monkeypatch) -> None:
    executed: list[tuple[str, list]] = []

    class FakeCursor:
        def execute(self, sql, params):
            executed.append((sql, list(params)))

        def fetchone(self):
            return {"total": 0}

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

    monkeypatch.setattr("app.mentions.get_connection", lambda: FakeConn())
    monkeypatch.setattr("app.mentions.score_missing_mentions", lambda org_id: 0)
    search_mentions(
        org_id="1",
        q="dashboard",
        date_from="2026-01-01",
        date_to="2026-01-31",
        page=1,
    )
    assert executed
    for sql, params in executed:
        normalized = " ".join(sql.split()).lower()
        assert "m.org_id = %s" in normalized
        assert "websearch_to_tsquery('english', %s)" in normalized
        assert params[0] == "1"
        assert "dashboard" in params
