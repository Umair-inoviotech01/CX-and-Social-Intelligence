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


def test_viewer_cannot_review_finding(monkeypatch) -> None:
    _auth(monkeypatch, role="viewer")
    monkeypatch.setattr("app.main.audit", lambda *args, **kwargs: None)
    response = client.post(
        "/media/5/findings/9/review",
        headers=AUTH_HEADERS,
        json={"review_status": "confirmed"},
    )
    assert response.status_code == 403


def test_review_finding_is_org_scoped_and_audited(monkeypatch) -> None:
    _auth(monkeypatch, role="agent")
    captured = {}
    audited = {}

    def fake_review_media_finding(**kwargs):
        captured.update(kwargs)
        return {
            "id": kwargs["finding_id"],
            "asset_id": kwargs["asset_id"],
            "org_id": kwargs["org_id"],
            "kind": "transcript",
            "text": "hello coffee",
            "review_status": kwargs["review_status"],
        }

    def fake_audit(org_id, user_id, action, target):
        audited.update(
            {
                "org_id": org_id,
                "user_id": user_id,
                "action": action,
                "target": target,
            }
        )

    monkeypatch.setattr("app.main.review_media_finding", fake_review_media_finding)
    monkeypatch.setattr("app.main.audit", fake_audit)
    response = client.post(
        "/media/5/findings/9/review",
        headers=AUTH_HEADERS,
        json={"review_status": "rejected"},
    )
    assert response.status_code == 200
    assert captured == {
        "org_id": "1",
        "asset_id": 5,
        "finding_id": 9,
        "review_status": "rejected",
    }
    assert audited["action"] == "media.finding.rejected"
    assert audited["target"]["id"] == 9
    assert "sb_secret" not in response.text.lower()


def test_detail_includes_review_status_and_keyframes(monkeypatch) -> None:
    _auth(monkeypatch, role="viewer")

    def fake_get_media_asset(*, org_id, asset_id):
        return {
            "id": asset_id,
            "org_id": org_id,
            "type": "video",
            "status": "ready",
            "signed_url": "https://signed.example/asset",
            "findings": [
                {
                    "id": 3,
                    "kind": "transcript",
                    "text": "hello",
                    "confidence": 0.9,
                    "provider": "faster-whisper",
                    "start_sec": 0.2,
                    "end_sec": 1.1,
                    "review_status": "pending",
                }
            ],
            "keyframes": [
                {
                    "id": 1,
                    "start_sec": 0.0,
                    "signed_url": "https://signed.example/frame",
                }
            ],
        }

    monkeypatch.setattr("app.main.get_media_asset", fake_get_media_asset)
    response = client.get("/media/5", headers=AUTH_HEADERS)
    body = response.json()
    assert response.status_code == 200
    assert body["findings"][0]["review_status"] == "pending"
    assert body["keyframes"][0]["signed_url"].startswith("https://")
