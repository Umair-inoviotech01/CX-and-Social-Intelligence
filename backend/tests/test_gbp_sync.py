from fastapi.testclient import TestClient

from app.auth import AuthUser
from app.gbp.mock import MockGbpClient
from app.gbp.sync import sync_gbp_data
from app.main import app
from worker import process_job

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


class FakeCursor:
    def __init__(self) -> None:
        self.statements: list[tuple[str, tuple | list | None]] = []
        self.rowcount = 1
        self._row = None
        self._rows: list[dict] = []
        self.next_location_id = 1

    def execute(self, sql, params=None):
        self.statements.append((sql, params))
        normalized = " ".join(sql.split()).lower()
        if "insert into public.locations" in normalized:
            google_name = params[1]
            self._row = {"id": self.next_location_id, "google_name": google_name}
            self.next_location_id += 1
        elif "update public.sync_runs" in normalized:
            self.rowcount = 1

    def fetchone(self):
        return self._row

    def fetchall(self):
        return self._rows

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None


class FakeConn:
    def __init__(self) -> None:
        self.cursor_obj = FakeCursor()
        self.commits = 0
        self.archived: list[int] = []
        self.retried: list[int] = []
        self.statements = self.cursor_obj.statements
        self.sync_updates: list = []

    def cursor(self):
        return self.cursor_obj

    def commit(self):
        self.commits += 1

    def rollback(self):
        return None


def test_gbp_sync_requires_admin_or_manager(monkeypatch) -> None:
    _auth(monkeypatch, role="viewer")
    response = client.post("/gbp/sync", headers=AUTH_HEADERS)
    assert response.status_code == 403


def test_gbp_sync_enqueues_org_job(monkeypatch) -> None:
    _auth(monkeypatch, role="manager")
    monkeypatch.setattr(
        "app.main.start_gbp_sync",
        lambda org_id: {
            "id": 21,
            "org_id": org_id,
            "kind": "gbp",
            "status": "queued",
            "msg_id": 8,
        },
    )
    response = client.post("/gbp/sync", headers=AUTH_HEADERS)
    assert response.status_code == 200
    assert response.json()["org_id"] == "1"
    assert response.json()["status"] == "queued"


def test_reviews_endpoint_passes_filters(monkeypatch) -> None:
    _auth(monkeypatch, role="viewer")
    captured = {}

    def fake_list_reviews(**kwargs):
        captured.update(kwargs)
        return {
            "org_id": kwargs["org_id"],
            "page": kwargs["page"],
            "reviews": [],
            "total": 0,
        }

    monkeypatch.setattr("app.main.list_reviews", fake_list_reviews)
    response = client.get(
        "/reviews?location=3&rating=5&status=new&page=2",
        headers=AUTH_HEADERS,
    )
    assert response.status_code == 200
    assert captured == {
        "org_id": "1",
        "location_id": 3,
        "rating": 5,
        "status": "new",
        "page": 2,
    }


def test_locations_and_metrics_are_org_scoped(monkeypatch) -> None:
    _auth(monkeypatch, role="viewer")
    monkeypatch.setattr(
        "app.main.list_locations",
        lambda org_id: {"org_id": org_id, "locations": [{"id": 1, "title": "Northstar"}]},
    )
    monkeypatch.setattr(
        "app.main.list_metrics",
        lambda **kwargs: {
            "org_id": kwargs["org_id"],
            "location_id": kwargs.get("location_id"),
            "metrics": [],
        },
    )
    locations = client.get("/locations", headers=AUTH_HEADERS)
    metrics = client.get("/metrics?location=3", headers=AUTH_HEADERS)
    assert locations.status_code == 200
    assert locations.json()["org_id"] == "1"
    assert metrics.status_code == 200
    assert metrics.json()["location_id"] == 3


def test_sync_gbp_data_upserts_locations_reviews_and_metrics() -> None:
    conn = FakeConn()
    fetched, inserted = sync_gbp_data(conn, org_id="1", client=MockGbpClient())
    sql = [" ".join(statement.split()).lower() for statement, _ in conn.statements]
    assert fetched == 3 + 20 + (3 * 30 * 3)
    assert inserted == fetched
    assert any("insert into public.locations" in item and "on conflict (org_id, google_name)" in item for item in sql)
    assert any("insert into public.reviews" in item and "on conflict (org_id, google_name)" in item for item in sql)
    assert any("insert into public.daily_metrics" in item and "on conflict (location_id, date, metric)" in item for item in sql)
    location_params = [
        params for statement, params in conn.statements if "insert into public.locations" in statement.lower()
    ]
    assert all(params[0] == "1" for params in location_params)


def test_gbp_worker_job_retries_then_records_failure(monkeypatch) -> None:
    conn = FakeConn()

    def boom(*args, **kwargs):
        raise RuntimeError("gbp unavailable")

    monkeypatch.setattr("app.gbp.sync.sync_gbp_data", boom)
    job = {
        "msg_id": 11,
        "read_ct": 1,
        "message": {"type": "gbp", "org_id": 1, "sync_run_id": 44},
    }

    def fake_retry(connection, msg_id):
        connection.retried.append(msg_id)

    def fake_archive(connection, msg_id):
        connection.archived.append(msg_id)

    monkeypatch.setattr("worker.retry_job", fake_retry)
    monkeypatch.setattr("worker.archive_job", fake_archive)
    monkeypatch.setattr("worker.mark_sync_run_running", lambda *args, **kwargs: None)
    monkeypatch.setattr("worker.record_sync_run_error", lambda *args, **kwargs: None)
    monkeypatch.setattr("worker.mark_sync_run_failed", lambda *args, **kwargs: None)

    assert process_job(conn, job) == "retry"
    assert conn.retried == [11]

    job["read_ct"] = 5
    assert process_job(conn, job) == "failed"
    assert conn.archived == [11]
