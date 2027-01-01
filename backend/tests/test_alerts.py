from datetime import date

from fastapi.testclient import TestClient

from app.alerts import evaluate_negative_share, evaluate_new_matches, evaluate_volume_spike
from app.auth import AuthUser
from app.main import app
from app.reputation import FORMULA, build_reputation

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


def test_reputation_formula_and_shares(monkeypatch) -> None:
    executed = {}

    class FakeCursor:
        def execute(self, sql, params):
            executed["sql"] = sql
            executed["params"] = params

        def fetchone(self):
            return {"positive": 2, "neutral": 6, "negative": 2}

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

    monkeypatch.setattr("app.reputation.get_connection", lambda: FakeConn())
    result = build_reputation(org_id="1")
    assert result["scored"] == 10
    assert result["positive_share"] == 0.2
    assert result["neutral_share"] == 0.6
    assert result["negative_share"] == 0.2
    assert result["formula"] == FORMULA
    assert "m.org_id = %s" in " ".join(executed["sql"].split()).lower()
    assert executed["params"][0] == "1"


def test_reputation_query_filters_org_id(monkeypatch) -> None:
    executed = {}

    class FakeCursor:
        def execute(self, sql, params):
            executed["sql"] = sql
            executed["params"] = params

        def fetchone(self):
            return {"positive": 0, "neutral": 0, "negative": 0}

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

    monkeypatch.setattr("app.reputation.get_connection", lambda: FakeConn())
    build_reputation(org_id="7", query_id=3)
    normalized = " ".join(executed["sql"].split()).lower()
    assert "m.org_id = %s" in normalized
    assert "qm.org_id = m.org_id" in normalized
    assert executed["params"][0] == "7"
    assert executed["params"][1] == 3


def test_volume_spike_requires_minimum_and_average(monkeypatch) -> None:
    today = date(2026, 12, 31)

    def fake_volumes(**kwargs):
        return {
            date(2026, 12, 24): 2,
            date(2026, 12, 25): 2,
            date(2026, 12, 26): 2,
            date(2026, 12, 27): 2,
            date(2026, 12, 28): 2,
            date(2026, 12, 29): 2,
            date(2026, 12, 30): 2,
            today: 10,
        }

    monkeypatch.setattr("app.alerts._daily_volumes", fake_volumes)
    rule = {
        "org_id": 1,
        "query_id": None,
        "min_count": 5,
        "threshold": 1,
    }
    result = evaluate_volume_spike(rule, today=today)
    assert result is not None
    assert result["fingerprint"] == "volume_spike:2026-12-31"
    assert result["payload"]["today_count"] == 10
    assert result["payload"]["seven_day_average"] == 2

    rule["min_count"] = 20
    assert evaluate_volume_spike(rule, today=today) is None


def test_negative_share_uses_threshold(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.alerts.build_reputation",
        lambda org_id, query_id=None: {
            "negative": 4,
            "scored": 10,
            "negative_share": 0.4,
            "formula": FORMULA,
        },
    )
    rule = {"org_id": 1, "query_id": None, "min_count": 5, "threshold": 0.3}
    result = evaluate_negative_share(rule, today=date(2026, 12, 31))
    assert result is not None
    assert result["fingerprint"] == "negative_share:2026-12-31"
    rule["threshold"] = 0.5
    assert evaluate_negative_share(rule, today=date(2026, 12, 31)) is None


def test_new_matches_skips_seen_keys(monkeypatch) -> None:
    updates = {}
    monkeypatch.setattr(
        "app.alerts._current_match_keys",
        lambda org_id, query_id: ["1:10:0:mention", "1:11:0:mention"],
    )
    monkeypatch.setattr(
        "app.alerts._update_rule_state",
        lambda org_id, rule_id, state: updates.update(state),
    )
    rule = {
        "id": 4,
        "org_id": 1,
        "query_id": 1,
        "state": {"seen_keys": ["1:10:0:mention"]},
    }
    result = evaluate_new_matches(rule)
    assert result is not None
    assert result["payload"]["new_count"] == 1
    assert updates["seen_keys"] == ["1:10:0:mention", "1:11:0:mention"]

    rule["state"] = {"seen_keys": ["1:10:0:mention", "1:11:0:mention"]}
    assert evaluate_new_matches(rule) is None


def test_viewer_cannot_create_alert_rule(monkeypatch) -> None:
    _auth(monkeypatch, role="viewer")
    response = client.post(
        "/alert-rules",
        headers=AUTH_HEADERS,
        json={"name": "Spike", "kind": "volume_spike", "min_count": 5},
    )
    assert response.status_code == 403


def test_create_rule_is_org_scoped_and_audited(monkeypatch) -> None:
    _auth(monkeypatch, role="agent")
    captured = {}
    audited = {}

    def fake_create_alert_rule(**kwargs):
        captured.update(kwargs)
        return {
            "id": 9,
            "org_id": kwargs["org_id"],
            "name": kwargs["name"],
            "kind": kwargs["kind"],
            "min_count": kwargs["min_count"],
        }

    def fake_audit(org_id, user_id, action, target):
        audited.update({"org_id": org_id, "action": action, "target": target})

    monkeypatch.setattr("app.main.create_alert_rule", fake_create_alert_rule)
    monkeypatch.setattr("app.main.audit", fake_audit)
    response = client.post(
        "/alert-rules",
        headers=AUTH_HEADERS,
        json={"name": "Spike", "kind": "volume_spike", "min_count": 5, "threshold": 1},
    )
    assert response.status_code == 200
    assert captured["org_id"] == "1"
    assert audited["action"] == "alert_rule.created"


def test_duplicate_alert_insert_is_ignored(monkeypatch) -> None:
    executed = []

    class FakeCursor:
        def execute(self, sql, params):
            executed.append((sql, params))

        def fetchone(self):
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

    monkeypatch.setattr("app.alerts.get_connection", lambda: FakeConn())
    from app.alerts import _insert_alert

    inserted = _insert_alert(
        org_id="1",
        rule_id=2,
        kind="volume_spike",
        title="Volume spike",
        body="dup",
        payload={},
        fingerprint="volume_spike:2026-12-31",
    )
    sql = " ".join(executed[0][0].split()).lower()
    assert inserted is False
    assert "on conflict (org_id, rule_id, fingerprint) do nothing" in sql
    assert executed[0][1][0] == "1"
