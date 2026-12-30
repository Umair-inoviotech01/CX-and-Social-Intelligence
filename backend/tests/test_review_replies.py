from fastapi.testclient import TestClient

from app.auth import AuthUser
from app.main import app

client = TestClient(app)
AUTH_HEADERS = {"Authorization": "Bearer valid", "X-Org-Id": "1"}


def _auth(monkeypatch, role: str = "agent") -> None:
    monkeypatch.setattr(
        "app.auth.verify_access_token",
        lambda token: AuthUser(id="user-1", email="user@example.com"),
    )
    monkeypatch.setattr(
        "app.auth.get_membership",
        lambda user_id, org_id: {"user_id": user_id, "org_id": org_id, "role": role},
    )


def test_reply_rejects_viewer(monkeypatch) -> None:
    _auth(monkeypatch, role="viewer")
    response = client.post(
        "/reviews/4/reply",
        headers=AUTH_HEADERS,
        json={"text": "Thanks for visiting"},
    )
    assert response.status_code == 403


def test_reply_creates_pending_reply_and_audits(monkeypatch) -> None:
    _auth(monkeypatch, role="agent")
    audited = []
    monkeypatch.setattr(
        "app.main.create_review_reply",
        lambda **kwargs: {
            "id": 9,
            "org_id": kwargs["org_id"],
            "review_id": kwargs["review_id"],
            "text": kwargs["text"],
            "state": "pending",
            "user_id": kwargs["user_id"],
        },
    )
    monkeypatch.setattr(
        "app.main.audit",
        lambda org_id, user_id, action, target: audited.append(
            (org_id, user_id, action, target)
        ),
    )
    response = client.post(
        "/reviews/4/reply",
        headers=AUTH_HEADERS,
        json={"text": "Thanks for visiting"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["state"] == "pending"
    assert payload["review_id"] == 4
    assert audited == [
        ("1", "user-1", "review.reply", {"type": "review", "id": 4, "reply_id": 9})
    ]


def test_metrics_accepts_date_range(monkeypatch) -> None:
    _auth(monkeypatch, role="viewer")
    captured = {}

    def fake_list_metrics(**kwargs):
        captured.update(kwargs)
        return {"org_id": kwargs["org_id"], "metrics": []}

    monkeypatch.setattr("app.main.list_metrics", fake_list_metrics)
    response = client.get(
        "/metrics?from=2026-12-01&to=2026-12-29",
        headers=AUTH_HEADERS,
    )
    assert response.status_code == 200
    assert captured["date_from"] == "2026-12-01"
    assert captured["date_to"] == "2026-12-29"
    assert captured["org_id"] == "1"
