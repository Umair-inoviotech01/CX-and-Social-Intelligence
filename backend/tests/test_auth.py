from fastapi.testclient import TestClient

from app.auth import AuthUser
from app.main import app

client = TestClient(app)


def test_me_requires_access_token() -> None:
    response = client.get("/api/me")
    assert response.status_code == 401


def test_records_requires_org_header(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.auth.verify_access_token",
        lambda token: AuthUser(id="user-1", email="user@example.com"),
    )
    response = client.get("/api/records", headers={"Authorization": "Bearer valid"})
    assert response.status_code == 400
    assert "org_id" in response.json()["detail"]


def test_records_rejects_non_member(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.auth.verify_access_token",
        lambda token: AuthUser(id="user-1", email="user@example.com"),
    )
    monkeypatch.setattr("app.auth.get_membership", lambda user_id, org_id: None)
    response = client.get(
        "/api/records",
        headers={"Authorization": "Bearer valid", "X-Org-Id": "1"},
    )
    assert response.status_code == 403


def test_require_roles_rejects_viewer_for_admin_route(monkeypatch) -> None:
    from app.auth import require
    from fastapi import Depends, FastAPI

    role_app = FastAPI()

    @role_app.get("/admin")
    def admin_only(auth=Depends(require("admin"))):
        return {"role": auth.role}

    monkeypatch.setattr(
        "app.auth.verify_access_token",
        lambda token: AuthUser(id="user-1", email="user@example.com"),
    )
    monkeypatch.setattr(
        "app.auth.get_membership",
        lambda user_id, org_id: {"user_id": user_id, "org_id": org_id, "role": "viewer"},
    )
    role_client = TestClient(role_app)
    response = role_client.get(
        "/admin",
        headers={"Authorization": "Bearer valid", "X-Org-Id": "1"},
    )
    assert response.status_code == 403


def test_records_allows_member_and_filters_by_org_id(monkeypatch) -> None:
    audited: list[tuple] = []
    monkeypatch.setattr(
        "app.auth.verify_access_token",
        lambda token: AuthUser(id="user-1", email="user@example.com"),
    )
    monkeypatch.setattr(
        "app.auth.get_membership",
        lambda user_id, org_id: {"user_id": user_id, "org_id": org_id, "role": "admin"},
    )
    monkeypatch.setattr(
        "app.main.audit",
        lambda org_id, user_id, action, target: audited.append(
            (org_id, user_id, action, target)
        ),
    )
    response = client.get(
        "/api/records",
        headers={"Authorization": "Bearer valid", "X-Org-Id": "1"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["org_id"] == "1"
    assert payload["records"] == [{"id": "1", "org_id": "1", "label": "alpha"}]
    assert audited == [("1", "user-1", "records.list", {"type": "records", "id": "1"})]


def test_me_returns_memberships(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.auth.verify_access_token",
        lambda token: AuthUser(id="user-1", email="user@example.com"),
    )
    monkeypatch.setattr(
        "app.main.list_memberships",
        lambda user_id: [{"org_id": 1, "role": "admin", "name": "Test Organization"}],
    )
    response = client.get("/api/me", headers={"Authorization": "Bearer valid"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["user"]["email"] == "user@example.com"
    assert payload["memberships"][0]["role"] == "admin"
