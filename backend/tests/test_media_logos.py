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


def test_logo_list_requires_auth() -> None:
    response = client.get("/media/logos")
    assert response.status_code == 401


def test_viewer_cannot_upload_logo(monkeypatch) -> None:
    _auth(monkeypatch, role="viewer")
    response = client.post(
        "/media/logos",
        headers=AUTH_HEADERS,
        data={"name": "Northstar"},
        files={"file": ("logo.png", b"png-bytes", "image/png")},
    )
    assert response.status_code == 403


def test_logo_upload_and_list_are_org_scoped(monkeypatch) -> None:
    _auth(monkeypatch, role="agent")
    captured = {}

    async def fake_read_logo_upload(file):
        captured["filename"] = file.filename
        return b"png-bytes", "image/png", ".png"

    def fake_create_media_logo(**kwargs):
        captured.update(kwargs)
        return {
            "id": 3,
            "org_id": kwargs["org_id"],
            "name": kwargs["name"],
            "signed_url": "https://signed.example/logo",
            "signed_url_expires_in": 60,
        }

    def fake_list_media_logos(*, org_id):
        captured["list_org_id"] = org_id
        return {
            "org_id": org_id,
            "logos": [{"id": 3, "name": "Northstar", "signed_url": "https://signed.example/logo"}],
        }

    monkeypatch.setattr("app.main.read_logo_upload", fake_read_logo_upload)
    monkeypatch.setattr("app.main.create_media_logo", fake_create_media_logo)
    monkeypatch.setattr("app.main.list_media_logos", fake_list_media_logos)

    created = client.post(
        "/media/logos",
        headers=AUTH_HEADERS,
        data={"name": "Northstar"},
        files={"file": ("logo.png", b"png-bytes", "image/png")},
    )
    listed = client.get("/media/logos", headers=AUTH_HEADERS)
    assert created.status_code == 200
    assert listed.status_code == 200
    assert captured["org_id"] == "1"
    assert captured["list_org_id"] == "1"
    assert captured["name"] == "Northstar"
    assert listed.json()["logos"][0]["name"] == "Northstar"
    assert "sb_secret" not in created.text.lower()
