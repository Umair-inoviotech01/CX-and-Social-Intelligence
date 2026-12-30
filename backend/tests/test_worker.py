from typing import Any

import pytest

from app.org_scope import OrgScopeError
from worker import (
    MAX_ATTEMPTS,
    QUEUE_NAME,
    VISIBILITY_TIMEOUT_SECONDS,
    handle_job,
    process_job,
    read_jobs,
)


class FakeCursor:
    def __init__(self, conn: "FakeConnection") -> None:
        self.conn = conn
        self.rowcount = 1
        self._rows: list[dict[str, Any]] = []

    def execute(self, sql: str, params: tuple[Any, ...] | None = None) -> None:
        self.conn.statements.append((sql, params))
        normalized = " ".join(sql.split()).lower()
        if "from pgmq.read" in normalized:
            self._rows = list(self.conn.jobs)
        elif "from public.sources" in normalized:
            self._rows = list(self.conn.sources)
            if params:
                source_id, org_id = params
                self._rows = [
                    row
                    for row in self.conn.sources
                    if row["id"] == source_id and str(row["org_id"]) == str(org_id)
                ]
        elif "insert into public.mentions" in normalized:
            self.rowcount = 1
        elif "update public.sources" in normalized:
            self.rowcount = 1 if self.conn.sources else 0
        elif "update public.sync_runs" in normalized:
            self.rowcount = 1 if self.conn.sync_run_exists else 0
            self.conn.sync_updates.append(params)
        elif "pgmq.archive" in normalized:
            self.conn.archived.append(params[1] if params else None)
        elif "pgmq.set_vt" in normalized:
            self.conn.retried.append(params[1] if params else None)
            self._rows = [{"msg_id": params[1]}] if params else []
        else:
            self._rows = []

    def fetchall(self) -> list[dict[str, Any]]:
        return self._rows

    def fetchone(self) -> dict[str, Any] | None:
        return self._rows[0] if self._rows else None

    def __enter__(self) -> "FakeCursor":
        return self

    def __exit__(self, *args: object) -> None:
        return None


class FakeConnection:
    def __init__(self) -> None:
        self.statements: list[tuple[str, tuple[Any, ...] | None]] = []
        self.jobs: list[dict[str, Any]] = []
        self.sources = [
            {
                "id": 10,
                "org_id": 1,
                "type": "sample",
                "query": "",
                "cursor": None,
            }
        ]
        self.sync_run_exists = True
        self.sync_updates: list[tuple[Any, ...] | None] = []
        self.archived: list[int] = []
        self.retried: list[int] = []
        self.commits = 0

    def cursor(self) -> FakeCursor:
        return FakeCursor(self)

    def commit(self) -> None:
        self.commits += 1


def _job(read_ct: int = 1, **payload: Any) -> dict[str, Any]:
    message = {"org_id": 1, "source_id": 10, "sync_run_id": 99}
    message.update(payload)
    return {"msg_id": 7, "read_ct": read_ct, "message": message}


def test_read_jobs_uses_visibility_timeout() -> None:
    conn = FakeConnection()
    conn.jobs = [_job()]
    jobs = read_jobs(conn, visibility_timeout=VISIBILITY_TIMEOUT_SECONDS, qty=1)
    sql, params = conn.statements[0]
    assert "pgmq.read" in sql
    assert params == (QUEUE_NAME, VISIBILITY_TIMEOUT_SECONDS, 1)
    assert jobs[0]["msg_id"] == 7


def test_success_archives_job_and_scopes_by_org_id() -> None:
    conn = FakeConnection()
    result = process_job(conn, _job())
    assert result == "succeeded"
    assert conn.archived == [7]
    assert conn.retried == []
    update_sql = [
        " ".join(sql.split()).lower()
        for sql, _ in conn.statements
        if "update public.sync_runs" in sql.lower()
    ]
    assert update_sql
    assert all("org_id" in sql for sql in update_sql)
    source_sql = [
        " ".join(sql.split()).lower()
        for sql, _ in conn.statements
        if "from public.sources" in sql.lower()
    ]
    assert source_sql
    assert all("org_id" in sql for sql in source_sql)


def test_failure_retries_before_max_attempts() -> None:
    conn = FakeConnection()
    conn.sources = []
    result = process_job(conn, _job(read_ct=MAX_ATTEMPTS - 1))
    assert result == "retry"
    assert conn.archived == []
    assert conn.retried == [7]


def test_fifth_failure_marks_sync_run_failed_and_archives() -> None:
    conn = FakeConnection()
    conn.sources = []
    result = process_job(conn, _job(read_ct=MAX_ATTEMPTS))
    assert result == "failed"
    assert conn.archived == [7]
    assert conn.retried == []
    failed_updates = [
        params
        for sql, params in conn.statements
        if "update public.sync_runs" in sql.lower() and "status = 'failed'" in sql.lower()
    ]
    assert failed_updates
    error, sync_run_id, org_id = failed_updates[0]
    assert sync_run_id == 99
    assert str(org_id) == "1"
    assert "source not found" in error


def test_handle_job_requires_org_id() -> None:
    conn = FakeConnection()
    with pytest.raises(OrgScopeError):
        handle_job(conn, _job(org_id=None))


def test_missing_org_id_on_fifth_attempt_archives_without_unscoped_update() -> None:
    conn = FakeConnection()
    result = process_job(conn, _job(read_ct=MAX_ATTEMPTS, org_id=None))
    assert result == "failed"
    assert conn.archived == [7]
    assert conn.sync_updates == []
