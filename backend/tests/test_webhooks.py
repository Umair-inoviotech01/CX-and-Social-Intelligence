import hashlib
import hmac
import json

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)
SECRET = "webhook-test-secret"


def _sign(body: bytes, secret: str = SECRET) -> str:
    return hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def _payload(event_id: str = "evt-1") -> bytes:
    return json.dumps({"event_id": event_id, "org_id": 1, "type": "mention.created"}).encode(
        "utf-8"
    )


def test_webhook_rejects_bad_signature(monkeypatch) -> None:
    monkeypatch.setenv("WEBHOOK_SECRET", SECRET)
    body = _payload()
    response = client.post(
        "/webhooks/test",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Webhook-Signature": "deadbeef",
        },
    )
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid webhook signature"


def test_webhook_stores_and_queues_once(monkeypatch) -> None:
    monkeypatch.setenv("WEBHOOK_SECRET", SECRET)
    stored: list[str] = []

    def fake_store_and_queue_event(*, provider, event_id, org_id, payload):
        stored.append(event_id)
        if stored.count(event_id) > 1:
            return {
                "status": "duplicate",
                "provider": provider,
                "event_id": event_id,
                "queued": False,
            }
        return {
            "status": "accepted",
            "provider": provider,
            "event_id": event_id,
            "queued": True,
        }

    monkeypatch.setattr("app.main.store_and_queue_event", fake_store_and_queue_event)
    body = _payload("evt-dup")
    headers = {
        "Content-Type": "application/json",
        "X-Webhook-Signature": _sign(body),
    }
    first = client.post("/webhooks/test", content=body, headers=headers)
    second = client.post("/webhooks/test", content=body, headers=headers)
    assert first.status_code == 200
    assert first.json()["queued"] is True
    assert second.status_code == 200
    assert second.json()["status"] == "duplicate"
    assert second.json()["queued"] is False
    assert stored == ["evt-dup", "evt-dup"]


def test_store_and_queue_event_skips_duplicate_insert(monkeypatch) -> None:
    from app.webhooks import store_and_queue_event

    queued: list[dict] = []
    inserts = {"count": 0}

    class FakeCursor:
        def execute(self, sql, params):
            self.sql = sql
            inserts["count"] += 1

        def fetchone(self):
            if inserts["count"] == 1:
                return {"id": 9, "org_id": 1, "provider": "test", "event_id": "evt-1"}
            return None

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

    class FakeConn:
        def cursor(self):
            return FakeCursor()

        def commit(self):
            return None

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

    monkeypatch.setattr("app.webhooks.get_connection", lambda: FakeConn())
    monkeypatch.setattr(
        "app.webhooks.enqueue_webhook_job",
        lambda conn, payload: queued.append(payload) or 44,
    )

    first = store_and_queue_event(
        provider="test",
        event_id="evt-1",
        org_id="1",
        payload={"event_id": "evt-1", "org_id": 1},
    )
    second = store_and_queue_event(
        provider="test",
        event_id="evt-1",
        org_id="1",
        payload={"event_id": "evt-1", "org_id": 1},
    )
    assert first["queued"] is True
    assert second["status"] == "duplicate"
    assert second["queued"] is False
    assert len(queued) == 1
