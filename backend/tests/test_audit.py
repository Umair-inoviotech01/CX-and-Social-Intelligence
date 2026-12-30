from app.audit import audit


def test_audit_requires_org_id(monkeypatch) -> None:
    executed: list[tuple] = []

    class FakeCursor:
        def execute(self, sql, params):
            executed.append((sql, params))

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

    monkeypatch.setattr("app.audit.get_connection", lambda: FakeConn())
    audit(1, "user-1", "records.list", {"type": "records", "id": 1})
    sql, params = executed[0]
    assert "insert into public.audit_logs" in sql
    assert "org_id" in sql
    assert params[0] == "1"
    assert params[1] == "user-1"
    assert params[2] == "records.list"
