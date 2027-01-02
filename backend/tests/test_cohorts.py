from fastapi.testclient import TestClient

from app.auth import AuthUser
from app.cohorts import compare_cohorts, compare_cohorts_csv, csv_safe_cell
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


class FakeCursor:
    def __init__(self, *, tags=None, metrics=None, themes=None, sources=None):
        self.executed = []
        self.tags = tags or {}
        self.metrics = metrics or {}
        self.themes = themes or {}
        self.sources = sources or []
        self._row = None
        self._rows = []

    def execute(self, sql, params=None):
        self.executed.append((sql, tuple(params or ())))
        sql_n = " ".join(sql.split()).lower()
        params = tuple(params or ())
        if "from public.tags" in sql_n and "where id = %s" in sql_n:
            tag = self.tags.get(int(params[0]))
            if tag and str(tag["org_id"]) == str(params[1]):
                self._row = tag
            else:
                self._row = None
            self._rows = [self._row] if self._row else []
            return
        if "from public.tags" in sql_n:
            org_id = str(params[0])
            self._rows = [
                tag for tag in self.tags.values() if str(tag["org_id"]) == org_id
            ]
            self._row = self._rows[0] if self._rows else None
            return
        if "from public.sources" in sql_n and "distinct type" in sql_n:
            self._rows = [{"type": item} for item in self.sources]
            self._row = self._rows[0] if self._rows else None
            return
        if "count(*) as volume" in sql_n:
            key = self._metric_key(sql_n, params)
            self._row = self.metrics.get(key) or {
                "volume": 0,
                "positive": 0,
                "neutral": 0,
                "negative": 0,
            }
            self._rows = [self._row]
            return
        if "from public.mention_themes" in sql_n or "join public.mention_themes" in sql_n:
            key = self._metric_key(sql_n, params)
            self._rows = list(self.themes.get(key) or [])
            self._row = self._rows[0] if self._rows else None
            return
        self._row = None
        self._rows = []

    def _metric_key(self, sql_n: str, params: tuple) -> str:
        if "mt.tag_id = %s" in sql_n:
            return f"tag:{params[1]}"
        if "s.type = %s" in sql_n:
            return f"source:{params[1]}"
        return "date"

    def fetchone(self):
        return self._row

    def fetchall(self):
        return list(self._rows)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None


class FakeConn:
    def __init__(self, cursor):
        self._cursor = cursor

    def cursor(self):
        return self._cursor

    def commit(self):
        return None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None


def test_cohort_compare_requires_auth() -> None:
    assert client.post("/cohorts/compare", json={"cohorts": []}).status_code == 401
    assert client.get("/cohorts/options").status_code == 401


def test_compare_rejects_wrong_cohort_count(monkeypatch) -> None:
    _auth(monkeypatch, "viewer")
    too_few = client.post(
        "/cohorts/compare",
        headers=AUTH_HEADERS,
        json={"cohorts": [{"kind": "source", "source": "youtube"}]},
    )
    too_many = client.post(
        "/cohorts/compare",
        headers=AUTH_HEADERS,
        json={
            "cohorts": [
                {"kind": "source", "source": "youtube"},
                {"kind": "source", "source": "rss"},
                {"kind": "source", "source": "web"},
                {"kind": "source", "source": "csv"},
                {"kind": "source", "source": "hackernews"},
            ]
        },
    )
    assert too_few.status_code == 400
    assert too_many.status_code == 400


def test_viewer_can_compare_cohorts(monkeypatch) -> None:
    _auth(monkeypatch, "viewer")
    captured = {}

    def fake_compare(*, org_id, cohorts):
        captured["org_id"] = org_id
        captured["cohorts"] = cohorts
        return {"org_id": org_id, "cohorts": [], "empty": True}

    monkeypatch.setattr("app.main.compare_cohorts", fake_compare)
    response = client.post(
        "/cohorts/compare",
        headers=AUTH_HEADERS,
        json={
            "cohorts": [
                {"kind": "brand", "tag_id": 1},
                {"kind": "competitor", "tag_id": 2},
            ]
        },
    )
    assert response.status_code == 200
    assert captured["org_id"] == "1"
    assert captured["cohorts"][0]["tag_id"] == 1


def test_compare_computes_share_sample_warning_and_zero_results(monkeypatch) -> None:
    cursor = FakeCursor(
        tags={
            1: {"id": 1, "org_id": 1, "name": "Sample brand", "type": "brand"},
            2: {"id": 2, "org_id": 1, "name": "Sample competitor", "type": "competitor"},
        },
        metrics={
            "tag:1": {"volume": 40, "positive": 20, "neutral": 10, "negative": 10},
            "tag:2": {"volume": 0, "positive": 0, "neutral": 0, "negative": 0},
        },
        themes={
            "tag:1": [{"id": 9, "name": "service", "mention_count": 8}],
            "tag:2": [],
        },
    )
    monkeypatch.setattr("app.cohorts.get_connection", lambda: FakeConn(cursor))
    monkeypatch.setattr("app.cohorts.score_missing_mentions", lambda org_id: 0)
    result = compare_cohorts(
        org_id="1",
        cohorts=[
            {"kind": "brand", "tag_id": 1},
            {"kind": "competitor", "tag_id": 2},
        ],
    )
    brand, competitor = result["cohorts"]
    assert result["org_id"] == "1"
    assert brand["volume"] == 40
    assert brand["sample_size"] == 40
    assert brand["share_of_voice"] == 1.0
    assert brand["positive_share"] == 0.5
    assert brand["top_themes"][0]["name"] == "service"
    assert brand["low_sample"] is False
    assert competitor["empty"] is True
    assert competitor["sample_size"] == 0
    assert competitor["share_of_voice"] == 0.0
    assert competitor["top_themes"] == []
    assert "No mentions in this cohort." in competitor["warnings"]
    mention_sql = next(sql for sql, _params in cursor.executed if "count(*) as volume" in sql.lower())
    assert "m.org_id = %s" in " ".join(mention_sql.split()).lower()
    assert cursor.executed[0][1][1] == "1"


def test_low_sample_warns_below_30(monkeypatch) -> None:
    cursor = FakeCursor(
        metrics={
            "source:youtube": {"volume": 12, "positive": 6, "neutral": 4, "negative": 2},
            "source:rss": {"volume": 18, "positive": 3, "neutral": 10, "negative": 5},
        }
    )
    monkeypatch.setattr("app.cohorts.get_connection", lambda: FakeConn(cursor))
    monkeypatch.setattr("app.cohorts.score_missing_mentions", lambda org_id: 0)
    result = compare_cohorts(
        org_id="1",
        cohorts=[
            {"kind": "source", "source": "youtube"},
            {"kind": "source", "source": "rss"},
        ],
    )
    assert result["cohorts"][0]["share_of_voice"] == 0.4
    assert result["cohorts"][1]["share_of_voice"] == 0.6
    assert result["cohorts"][0]["low_sample"] is True
    assert "below 30" in result["cohorts"][0]["warnings"][0]
    assert any("below 30" in item for item in result["warnings"])


def test_compare_sql_filters_org_id_for_date_range(monkeypatch) -> None:
    cursor = FakeCursor(
        metrics={"date": {"volume": 5, "positive": 1, "neutral": 3, "negative": 1}}
    )
    monkeypatch.setattr("app.cohorts.get_connection", lambda: FakeConn(cursor))
    monkeypatch.setattr("app.cohorts.score_missing_mentions", lambda org_id: 0)
    result = compare_cohorts(
        org_id="1",
        cohorts=[
            {"kind": "date_range", "from": "2026-12-01", "to": "2026-12-15"},
            {"kind": "date_range", "from": "2026-12-16", "to": "2026-12-31"},
        ],
    )
    assert result["compared_volume"] == 10
    for sql, params in cursor.executed:
        normalized = " ".join(sql.split()).lower()
        if "from public.mentions m" in normalized:
            assert "m.org_id = %s" in normalized
            assert "s.org_id = m.org_id" in normalized
            assert params[0] == "1"


def test_other_org_tag_is_not_found(monkeypatch) -> None:
    cursor = FakeCursor(
        tags={1: {"id": 1, "org_id": 2, "name": "Other brand", "type": "brand"}}
    )
    monkeypatch.setattr("app.cohorts.get_connection", lambda: FakeConn(cursor))
    monkeypatch.setattr("app.cohorts.score_missing_mentions", lambda org_id: 0)
    try:
        compare_cohorts(
            org_id="1",
            cohorts=[
                {"kind": "brand", "tag_id": 1},
                {"kind": "source", "source": "youtube"},
            ],
        )
        raise AssertionError("expected HTTPException")
    except Exception as exc:
        assert getattr(exc, "status_code", None) == 404


def test_csv_safe_cell_blocks_formula_injection() -> None:
    assert csv_safe_cell("=CMD()") == "'=CMD()"
    assert csv_safe_cell("+1+1") == "'+1+1"
    assert csv_safe_cell("-2+3") == "'-2+3"
    assert csv_safe_cell("@SUM(A1)") == "'@SUM(A1)"
    assert csv_safe_cell("  =1+1") == "'  =1+1"
    assert csv_safe_cell("plain") == "plain"


def test_compare_csv_escapes_formula_theme_names(monkeypatch) -> None:
    cursor = FakeCursor(
        tags={
            1: {"id": 1, "org_id": 1, "name": "Sample brand", "type": "brand"},
            2: {"id": 2, "org_id": 1, "name": "=Hijack", "type": "competitor"},
        },
        metrics={
            "tag:1": {"volume": 2, "positive": 1, "neutral": 1, "negative": 0},
            "tag:2": {"volume": 1, "positive": 0, "neutral": 0, "negative": 1},
        },
        themes={
            "tag:1": [{"id": 9, "name": "=1+1", "mention_count": 2}],
            "tag:2": [],
        },
    )
    monkeypatch.setattr("app.cohorts.get_connection", lambda: FakeConn(cursor))
    monkeypatch.setattr("app.cohorts.score_missing_mentions", lambda org_id: 0)
    csv_text = compare_cohorts_csv(
        org_id="1",
        cohorts=[
            {"kind": "brand", "tag_id": 1},
            {"kind": "competitor", "tag_id": 2},
        ],
    )
    assert "'=Hijack" in csv_text
    assert "'=1+1" in csv_text
    assert csv_text.splitlines()[0].startswith("row_type,cohort,kind")


def test_viewer_can_export_compare_csv(monkeypatch) -> None:
    _auth(monkeypatch, "viewer")
    monkeypatch.setattr(
        "app.main.compare_cohorts_csv",
        lambda org_id, cohorts: "row_type,cohort\ncohort,Sample brand\n",
    )
    response = client.post(
        "/cohorts/compare.csv",
        headers=AUTH_HEADERS,
        json={
            "cohorts": [
                {"kind": "source", "source": "youtube"},
                {"kind": "source", "source": "hackernews"},
            ]
        },
    )
    assert response.status_code == 200
    assert "text/csv" in response.headers["content-type"]
    assert "Sample brand" in response.text


def test_compare_csv_requires_auth() -> None:
    assert client.post("/cohorts/compare.csv", json={"cohorts": []}).status_code == 401
