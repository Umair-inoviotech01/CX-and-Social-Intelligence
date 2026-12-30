from fastapi.testclient import TestClient

from app.auth import AuthUser
from app.gbp.changes import validate_change_against_google
from app.gbp.mock import MockGbpClient
from app.main import app
from worker import process_job

client = TestClient(app)
AUTH_HEADERS = {"Authorization": "Bearer valid", "X-Org-Id": "1"}


def _auth(monkeypatch, role: str = "manager") -> None:
    monkeypatch.setattr(
        "app.auth.verify_access_token",
        lambda token: AuthUser(id="user-1", email="user@example.com"),
    )
    monkeypatch.setattr(
        "app.auth.get_membership",
        lambda user_id, org_id: {"user_id": user_id, "org_id": org_id, "role": role},
    )


def test_preview_validation_detects_google_drift() -> None:
    change = {
        "mask": "phone,title",
        "old": {"phone": "+1-206-555-0100", "title": "Northstar Coffee"},
        "new": {"phone": "+1-206-555-9999", "title": "Northstar Coffee"},
    }
    google = {
        "phone": "+1-206-555-0000",
        "title": "Northstar Coffee",
    }
    result = validate_change_against_google(change, google)
    assert result["valid"] is False
    assert result["conflicts"] == ["phone"]
    assert result["fields"][0]["new"] == "+1-206-555-9999"


def test_agent_cannot_approve_or_reject(monkeypatch) -> None:
    _auth(monkeypatch, role="agent")
    approve = client.post("/listing-changes/4/approve", headers=AUTH_HEADERS)
    reject = client.post("/listing-changes/4/reject", headers=AUTH_HEADERS)
    assert approve.status_code == 403
    assert reject.status_code == 403


def test_manager_approve_is_org_scoped_and_audited(monkeypatch) -> None:
    _auth(monkeypatch, role="manager")
    captured = {}
    audited = []

    def fake_approve(**kwargs):
        captured.update(kwargs)
        return {"id": kwargs["change_id"], "org_id": kwargs["org_id"], "status": "approved"}

    monkeypatch.setattr("app.main.approve_listing_change", fake_approve)
    monkeypatch.setattr(
        "app.main.audit",
        lambda org_id, user_id, action, target: audited.append(
            (org_id, user_id, action, target)
        ),
    )
    response = client.post("/listing-changes/9/approve", headers=AUTH_HEADERS)
    assert response.status_code == 200
    assert captured == {"org_id": "1", "change_id": 9, "user_id": "user-1"}
    assert audited == [
        ("1", "user-1", "listing.change_approve", {"type": "listing_change", "id": 9})
    ]


def test_preview_passes_org_and_change(monkeypatch) -> None:
    _auth(monkeypatch, role="viewer")
    captured = {}

    def fake_preview(**kwargs):
        captured.update(kwargs)
        return {
            "org_id": kwargs["org_id"],
            "old": {"phone": "old"},
            "new": {"phone": "new"},
            "validation": {"valid": True, "conflicts": [], "fields": []},
        }

    monkeypatch.setattr("app.main.preview_listing_change", fake_preview)
    response = client.get("/listing-changes/9/preview", headers=AUTH_HEADERS)
    assert response.status_code == 200
    assert captured == {"org_id": "1", "change_id": 9}
    assert response.json()["old"]["phone"] == "old"
    assert response.json()["new"]["phone"] == "new"


def test_mock_client_updates_only_requested_fields() -> None:
    gbp = MockGbpClient()
    google_name = "accounts/100/locations/brand-northstar"
    updated = gbp.update_location(google_name, {"phone": "+1-206-555-9999"})
    assert updated["phone"] == "+1-206-555-9999"
    assert updated["title"] == "Northstar Coffee"
    current = gbp.get_location(google_name)
    assert current is not None
    assert current["phone"] == "+1-206-555-9999"
    assert current["address"] == "1 Market Street, Seattle, WA"


def test_mock_validate_only_does_not_change_location() -> None:
    gbp = MockGbpClient()
    google_name = "accounts/100/locations/brand-northstar"
    before = gbp.get_location(google_name)
    gbp.update_location(google_name, {"phone": "+1-206-555-0000"}, validate_only=True)
    after = gbp.get_location(google_name)
    assert before is not None and after is not None
    assert after["phone"] == before["phone"]


class FakeCursor:
    def __init__(self) -> None:
        self.statements: list = []
        self.rowcount = 1
        self._row = None

    def execute(self, sql, params=None):
        self.statements.append((sql, params))

    def fetchone(self):
        return self._row

    def fetchall(self):
        return []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None


class FakeConn:
    def __init__(self) -> None:
        self.cursor_obj = FakeCursor()
        self.archived: list[int] = []
        self.retried: list[int] = []

    def cursor(self):
        return self.cursor_obj

    def commit(self):
        return None

    def rollback(self):
        return None


def test_listing_publish_job_calls_publisher(monkeypatch) -> None:
    conn = FakeConn()
    published = []

    def fake_publish(connection, org_id, change_id):
        published.append((org_id, change_id))
        return {"id": change_id, "status": "published"}

    monkeypatch.setattr("app.gbp.changes.publish_listing_change", fake_publish)
    monkeypatch.setattr("worker.archive_job", lambda connection, msg_id: connection.archived.append(msg_id))
    monkeypatch.setattr("worker.retry_job", lambda connection, msg_id: connection.retried.append(msg_id))
    job = {
        "msg_id": 15,
        "read_ct": 1,
        "message": {"type": "listing_publish", "org_id": 1, "change_id": 9},
    }
    assert process_job(conn, job) == "succeeded"
    assert published == [("1", 9)]
    assert conn.archived == [15]
