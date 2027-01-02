from fastapi.testclient import TestClient

from app.auth import AuthUser
from app.main import app
from app.sentiment import GeminiProvider, MockProvider, get_sentiment_provider
from app.sentiment_store import correct_mention_sentiment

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


def test_mock_provider_labels_text() -> None:
    result = MockProvider().analyze("The coffee was great")
    assert result["label"] == "positive"
    assert result["provider"] == "mock"
    assert result["topic"] == "coffee"
    assert 0 <= result["score"] <= 1


def test_gemini_provider_parses_json(monkeypatch) -> None:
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
                                    "text": '{"label":"negative","score":0.81,"topic":"service"}'
                                }
                            ]
                        }
                    }
                ]
            }

    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setattr("app.sentiment.gemini.httpx.post", lambda *args, **kwargs: FakeResponse())
    result = GeminiProvider().analyze("The wait was awful")
    assert result == {
        "label": "negative",
        "score": 0.81,
        "topic": "service",
        "provider": "gemini",
    }


def test_real_mentions_use_mock_when_gemini_fake_data_only(monkeypatch) -> None:
    monkeypatch.setenv("SENTIMENT_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setenv("GEMINI_FAKE_DATA_ONLY", "true")
    provider = get_sentiment_provider(for_real_mention=True)
    assert provider.provider == "mock"


def test_real_mentions_use_gemini_when_fake_data_only_is_off(monkeypatch) -> None:
    monkeypatch.setenv("SENTIMENT_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setenv("GEMINI_FAKE_DATA_ONLY", "false")
    provider = get_sentiment_provider(for_real_mention=True)
    assert provider.provider == "gemini"


def test_viewer_cannot_correct_sentiment(monkeypatch) -> None:
    _auth(monkeypatch, role="viewer")
    response = client.post(
        "/mentions/9/sentiment",
        headers=AUTH_HEADERS,
        json={"label": "positive"},
    )
    assert response.status_code == 403


def test_correction_is_org_scoped_and_audited(monkeypatch) -> None:
    _auth(monkeypatch, role="agent")
    captured = {}
    audited = {}

    def fake_correct_mention_sentiment(**kwargs):
        captured.update(kwargs)
        return {
            "id": kwargs["mention_id"],
            "org_id": kwargs["org_id"],
            "sentiment_label": kwargs["label"],
            "sentiment_provider": "manual",
        }

    def fake_audit(org_id, user_id, action, target):
        audited.update({"action": action, "target": target})

    monkeypatch.setattr("app.main.correct_mention_sentiment", fake_correct_mention_sentiment)
    monkeypatch.setattr("app.main.audit", fake_audit)
    response = client.post(
        "/mentions/9/sentiment",
        headers=AUTH_HEADERS,
        json={"label": "negative", "topic": "service"},
    )
    assert response.status_code == 200
    assert captured == {
        "org_id": "1",
        "mention_id": 9,
        "label": "negative",
        "topic": "service",
    }
    assert audited["action"] == "mention.sentiment.corrected"


def test_trends_passes_filters(monkeypatch) -> None:
    _auth(monkeypatch, role="viewer")
    captured = {}

    def fake_build_trends(**kwargs):
        captured.update(kwargs)
        return {"org_id": kwargs["org_id"], "by_day": [], "by_source": [], "by_query": []}

    monkeypatch.setattr("app.main.build_trends", fake_build_trends)
    response = client.get(
        "/sentiment/trends?from=2026-01-01&to=2026-01-31&source_id=2&query_id=3",
        headers=AUTH_HEADERS,
    )
    assert response.status_code == 200
    assert captured["org_id"] == "1"
    assert captured["source_id"] == 2
    assert captured["query_id"] == 3


def test_rescore_mock_mentions_sql_filters_org_id(monkeypatch) -> None:
    executed = []

    class FakeCursor:
        def execute(self, sql, params):
            executed.append((sql, params))

        def fetchall(self):
            return []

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

    monkeypatch.setenv("SENTIMENT_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setenv("GEMINI_FAKE_DATA_ONLY", "false")
    monkeypatch.setattr("app.sentiment_store.get_connection", lambda: FakeConn())
    from app.sentiment_store import rescore_mock_mentions

    assert rescore_mock_mentions(org_id="1") == 0
    sql, params = executed[0]
    normalized = " ".join(sql.split()).lower()
    assert "org_id = %s" in normalized
    assert "sentiment_provider = 'mock'" in normalized
    assert params == ("1",)


def test_correct_mention_sentiment_sql_filters_org_id(monkeypatch) -> None:
    executed = []

    class FakeCursor:
        def execute(self, sql, params):
            executed.append((sql, params))

        def fetchone(self):
            return {
                "id": 9,
                "org_id": 1,
                "sentiment_label": "positive",
                "sentiment_provider": "manual",
            }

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

    monkeypatch.setattr("app.sentiment_store.get_connection", lambda: FakeConn())
    correct_mention_sentiment(org_id="1", mention_id=9, label="positive")
    sql, params = executed[0]
    normalized = " ".join(sql.split()).lower()
    assert "org_id = %s" in normalized
    assert params[-1] == "1"
