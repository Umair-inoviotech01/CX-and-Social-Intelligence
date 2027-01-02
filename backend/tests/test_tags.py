from fastapi.testclient import TestClient

from app.auth import AuthUser
from app.main import app
from app.tags import SAMPLE_TAGS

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


def test_tags_require_auth() -> None:
    assert client.get("/tags").status_code == 401


def test_viewer_cannot_create_tag(monkeypatch) -> None:
    _auth(monkeypatch, "viewer")
    response = client.post(
        "/tags",
        headers=AUTH_HEADERS,
        json={"name": "Brand", "type": "brand"},
    )
    assert response.status_code == 403


def test_create_and_list_tags_are_org_scoped(monkeypatch) -> None:
    _auth(monkeypatch)
    executed: list[tuple[str, tuple]] = []

    class FakeCursor:
        def execute(self, sql, params=None):
            executed.append((sql, tuple(params or ())))

        def fetchone(self):
            return {
                "id": 4,
                "org_id": 1,
                "name": "Brand",
                "type": "brand",
                "created_at": None,
                "updated_at": None,
            }

        def fetchall(self):
            sql = executed[-1][0].lower()
            if "from public.tags" in sql:
                return [
                    {
                        "id": 4,
                        "org_id": 1,
                        "name": "Sample brand",
                        "type": "brand",
                        "created_at": None,
                        "updated_at": None,
                    }
                ]
            return []

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

    class FakeConn:
        def cursor(self):
            return FakeCursor()

        def commit(self):
            return None

        def rollback(self):
            return None

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

    monkeypatch.setattr("app.tags.get_connection", lambda: FakeConn())
    monkeypatch.setattr("app.main.audit", lambda *args, **kwargs: None)
    created = client.post(
        "/tags",
        headers=AUTH_HEADERS,
        json={"name": "Brand", "type": "brand"},
    )
    assert created.status_code == 200
    listed = client.get("/tags", headers=AUTH_HEADERS)
    assert listed.status_code == 200
    assert listed.json()["org_id"] == "1"
    assert listed.json()["tags"][0]["sample"] is True
    assert all("org_id" in sql.lower() for sql, _params in executed)
    assert any(params and params[0] == "1" for _sql, params in executed)


def test_invalid_tag_type_is_rejected(monkeypatch) -> None:
    _auth(monkeypatch)
    response = client.post(
        "/tags",
        headers=AUTH_HEADERS,
        json={"name": "Brand", "type": "other"},
    )
    assert response.status_code == 400


def test_sample_tags_are_clearly_labelled() -> None:
    assert SAMPLE_TAGS
    assert all(item["name"].startswith("Sample ") for item in SAMPLE_TAGS)
    assert {item["type"] for item in SAMPLE_TAGS} == {
        "brand",
        "competitor",
        "product",
        "location",
        "theme",
        "cohort",
    }


def test_seed_samples_requires_manager(monkeypatch) -> None:
    _auth(monkeypatch, "agent")
    response = client.post("/tags/seed-samples", headers=AUTH_HEADERS)
    assert response.status_code == 403
