from fastapi.testclient import TestClient

from app.auth import AuthUser
from app.main import app
from app.theme_store import extract_org_themes, normalize_theme_key, themes_are_similar, update_theme
from app.themes import GeminiThemeProvider, KeywordMockThemeProvider, get_theme_provider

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


def test_keyword_mock_extracts_whole_word_themes() -> None:
    hits = KeywordMockThemeProvider().extract("The wait was awful and I want a refund.")
    names = {hit["name"] for hit in hits}
    assert "wait time" in names
    assert "refunds" in names
    assert KeywordMockThemeProvider().extract("awaiting news") == []


def test_similar_themes_merge() -> None:
    assert themes_are_similar("wait", "wait time")
    assert themes_are_similar("pricing", "price")
    assert not themes_are_similar("storage", "linux")


def test_normalize_theme_key_keeps_unicode_letters() -> None:
    assert normalize_theme_key("کافی") == "کافی"
    assert normalize_theme_key("!!!") == ""
    assert themes_are_similar("کافی", "کافی")


def test_extract_uses_provider_hits_only(monkeypatch) -> None:
    executed = []

    class FakeCursor:
        def execute(self, sql, params=None):
            executed.append((sql, tuple(params or ())))

        def fetchall(self):
            sql = executed[-1][0].lower()
            if "from public.mentions m" in sql:
                return [
                    {
                        "id": 10,
                        "body": "Happy new year",
                        "sentiment_topic": "general",
                        "extra_text": "",
                    }
                ]
            return []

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

    monkeypatch.setattr("app.theme_store.get_connection", lambda: FakeConn())
    monkeypatch.setattr(
        "app.theme_store.get_theme_provider",
        lambda for_real_mention=True: KeywordMockThemeProvider(),
    )
    result = extract_org_themes(org_id="1")
    assert result["created"] == 0
    assert result["assigned"] == 0
    assert not any("insert into public.themes" in sql.lower() for sql, _params in executed)


def test_gemini_theme_provider_parses_json(monkeypatch) -> None:
    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": '{"themes":[{"name":"service","keywords":["wait"]}]}'
                                }
                            ]
                        }
                    }
                ]
            }

    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setattr("app.themes.gemini.httpx.post", lambda *args, **kwargs: FakeResponse())
    hits = GeminiThemeProvider().extract("The wait was awful")
    assert hits == [{"name": "service", "keywords": ["wait"], "provider": "gemini"}]


def test_real_mentions_use_keyword_mock_when_gemini_fake_data_only(monkeypatch) -> None:
    monkeypatch.setenv("THEME_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setenv("GEMINI_FAKE_DATA_ONLY", "true")
    provider = get_theme_provider(for_real_mention=True)
    assert provider.provider == "mock"


def test_gemini_theme_provider_used_for_fake_samples(monkeypatch) -> None:
    monkeypatch.setenv("THEME_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setenv("GEMINI_FAKE_DATA_ONLY", "true")
    provider = get_theme_provider(for_real_mention=False)
    assert provider.provider == "gemini"


def test_real_mentions_use_gemini_themes_when_fake_data_only_is_off(monkeypatch) -> None:
    monkeypatch.setenv("THEME_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setenv("GEMINI_FAKE_DATA_ONLY", "false")
    provider = get_theme_provider(for_real_mention=True)
    assert provider.provider == "gemini"


def test_themes_require_auth() -> None:
    assert client.get("/themes").status_code == 401


def test_viewer_cannot_rename_or_approve_theme(monkeypatch) -> None:
    _auth(monkeypatch, "viewer")
    rename = client.patch(
        "/themes/4",
        headers=AUTH_HEADERS,
        json={"name": "Queue delays"},
    )
    approve = client.patch(
        "/themes/4",
        headers=AUTH_HEADERS,
        json={"status": "approved"},
    )
    extract = client.post("/themes/extract", headers=AUTH_HEADERS)
    assert rename.status_code == 403
    assert approve.status_code == 403
    assert extract.status_code == 403


def test_list_themes_includes_real_example_mentions(monkeypatch) -> None:
    _auth(monkeypatch, "viewer")
    captured = {}

    def fake_list_themes(*, org_id):
        captured["org_id"] = org_id
        return {
            "org_id": org_id,
            "themes": [
                {
                    "id": 3,
                    "name": "wait time",
                    "status": "pending",
                    "example_mentions": [
                        {
                            "id": 10,
                            "body": "The wait was awful",
                            "source": "csv",
                        }
                    ],
                }
            ],
        }

    monkeypatch.setattr("app.main.list_themes", fake_list_themes)
    response = client.get("/themes", headers=AUTH_HEADERS)
    assert response.status_code == 200
    payload = response.json()
    assert captured["org_id"] == "1"
    assert payload["themes"][0]["example_mentions"][0]["body"] == "The wait was awful"


def test_rename_and_approve_are_org_scoped_and_audited(monkeypatch) -> None:
    _auth(monkeypatch, "agent")
    captured = {}
    audited = {}

    def fake_update_theme(**kwargs):
        captured.update(kwargs)
        return {
            "id": kwargs["theme_id"],
            "org_id": kwargs["org_id"],
            "name": kwargs["name"] or "wait time",
            "status": kwargs["status"] or "pending",
        }

    def fake_audit(org_id, user_id, action, target):
        audited.update({"action": action, "target": target, "org_id": org_id})

    monkeypatch.setattr("app.main.update_theme", fake_update_theme)
    monkeypatch.setattr("app.main.audit", fake_audit)
    response = client.patch(
        "/themes/4",
        headers=AUTH_HEADERS,
        json={"name": "Queue delays", "status": "approved"},
    )
    assert response.status_code == 200
    assert captured == {
        "org_id": "1",
        "theme_id": 4,
        "name": "Queue delays",
        "status": "approved",
    }
    assert audited["org_id"] == "1"
    assert audited["action"] == "theme.approved"


def test_extract_org_themes_sql_filters_org_id(monkeypatch) -> None:
    executed = []

    class FakeCursor:
        def execute(self, sql, params=None):
            executed.append((sql, tuple(params or ())))

        def fetchall(self):
            sql = executed[-1][0].lower()
            if "from public.mentions m" in sql:
                return [
                    {
                        "id": 10,
                        "body": "The wait was awful",
                        "sentiment_topic": "service",
                        "extra_text": "",
                    }
                ]
            return []

        def fetchone(self):
            sql = executed[-1][0].lower()
            if "insert into public.themes" in sql:
                return {"id": 7}
            if "from public.themes" in sql:
                return None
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

    monkeypatch.setattr("app.theme_store.get_connection", lambda: FakeConn())
    monkeypatch.setattr(
        "app.theme_store.get_theme_provider",
        lambda for_real_mention=True: KeywordMockThemeProvider(),
    )
    result = extract_org_themes(org_id="1")
    assert result["org_id"] == "1"
    mention_sql = next(sql for sql, _params in executed if "from public.mentions m" in sql.lower())
    assert "m.org_id = %s" in " ".join(mention_sql.split()).lower()
    assert executed[0][1][0] == "1"
    insert_theme = next(params for sql, params in executed if "insert into public.themes" in sql.lower())
    assert insert_theme[0] == "1"
    insert_link = next(
        params for sql, params in executed if "insert into public.mention_themes" in sql.lower()
    )
    assert insert_link[0] == "1"


def test_update_theme_sql_filters_org_id(monkeypatch) -> None:
    executed = []

    class FakeCursor:
        def execute(self, sql, params=None):
            executed.append((sql, tuple(params or ())))

        def fetchone(self):
            sql = executed[-1][0].lower()
            if "from public.themes" in sql and "name =" not in sql:
                return {
                    "id": 4,
                    "org_id": 1,
                    "name": "wait time",
                    "canonical_key": "wait time",
                    "status": "pending",
                    "provider": "mock",
                    "renamed": False,
                    "merged_into_id": None,
                    "created_at": None,
                    "updated_at": None,
                }
            if "update public.themes" in sql:
                return {
                    "id": 4,
                    "org_id": 1,
                    "name": "Queue delays",
                    "canonical_key": "wait time",
                    "status": "approved",
                    "provider": "mock",
                    "renamed": True,
                    "merged_into_id": None,
                    "created_at": None,
                    "updated_at": None,
                }
            return None

        def fetchall(self):
            return [
                {
                    "id": 10,
                    "body": "The wait was awful",
                    "author": "guest",
                    "published_at": None,
                    "url": None,
                    "source": "csv",
                }
            ]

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

    monkeypatch.setattr("app.theme_store.get_connection", lambda: FakeConn())
    theme = update_theme(org_id="1", theme_id=4, name="Queue delays", status="approved")
    assert theme["name"] == "Queue delays"
    assert theme["example_mentions"][0]["body"] == "The wait was awful"
    update_sql, update_params = next(
        (sql, params) for sql, params in executed if "update public.themes" in sql.lower()
    )
    normalized = " ".join(update_sql.split()).lower()
    assert "org_id = %s" in normalized
    assert update_params[-1] == "1"
