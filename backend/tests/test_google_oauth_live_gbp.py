import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.auth import AuthUser
from app.gbp.client import get_gbp_client
from app.gbp.live import LiveGbpClient
from app.gbp.mock import MockGbpClient
from app.gbp.oauth import access_token_for_org
from app.main import app
from app.org_scope import OrgScopeError

client = TestClient(app, follow_redirects=False)
AUTH_HEADERS = {"Authorization": "Bearer valid", "X-Org-Id": "1"}
MIGRATION = (
    Path(__file__).resolve().parents[2]
    / "supabase"
    / "migrations"
    / "004_oauth_states.sql"
)


def _auth(monkeypatch, role: str = "admin") -> None:
    monkeypatch.setattr(
        "app.auth.verify_access_token",
        lambda token: AuthUser(id="user-1", email="user@example.com"),
    )
    monkeypatch.setattr(
        "app.auth.get_membership",
        lambda user_id, org_id: {"user_id": user_id, "org_id": org_id, "role": role},
    )


def _oauth_env(monkeypatch) -> None:
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "google-client-id")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", "google-client-secret")
    monkeypatch.setenv(
        "GOOGLE_OAUTH_REDIRECT_URI",
        "http://127.0.0.1:18080/oauth/google/callback",
    )
    monkeypatch.setenv("GOOGLE_OAUTH_SUCCESS_URL", "http://127.0.0.1:15173/")
    monkeypatch.setenv("TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode("utf-8"))


class FakeCursor:
    def __init__(self, store: dict) -> None:
        self.store = store
        self._row = None

    def execute(self, sql, params=None):
        normalized = " ".join(sql.split()).lower()
        if "insert into public.oauth_states" in normalized:
            state, org_id, user_id, expires_at = params
            self.store["states"][state] = {
                "org_id": org_id,
                "user_id": user_id,
                "expires_at": expires_at,
            }
        elif "delete from public.oauth_states" in normalized:
            state = params[0]
            self._row = self.store["states"].pop(state, None)
        elif "insert into public.oauth_connections" in normalized:
            org_id, provider, encrypted = params
            self.store["tokens"][(str(org_id), provider)] = encrypted
        elif "select encrypted_token" in normalized:
            org_id, provider = params
            encrypted = self.store["tokens"].get((str(org_id), provider))
            self._row = {"encrypted_token": encrypted} if encrypted else None

    def fetchone(self):
        return self._row

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None


class FakeConn:
    def __init__(self, store: dict) -> None:
        self.store = store

    def cursor(self):
        return FakeCursor(self.store)

    def commit(self):
        return None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None


def _install_store(monkeypatch) -> dict:
    store = {"states": {}, "tokens": {}}
    monkeypatch.setattr("app.gbp.oauth.get_connection", lambda: FakeConn(store))
    monkeypatch.setattr("app.token_vault.get_connection", lambda: FakeConn(store))
    return store


def test_oauth_states_migration_is_org_scoped() -> None:
    sql = MIGRATION.read_text(encoding="utf-8").lower()
    assert "create table public.oauth_states" in sql
    assert "org_id" in sql
    assert "enable row level security" in sql
    assert "revoke all on table public.oauth_states from anon, authenticated" in sql
    assert "create policy" not in sql


def test_gbp_mode_selects_mock_by_default_and_live_with_org(monkeypatch) -> None:
    monkeypatch.setenv("GBP_MODE", "mock")
    assert isinstance(get_gbp_client(), MockGbpClient)
    monkeypatch.setenv("GBP_MODE", "live")
    try:
        get_gbp_client()
        raise AssertionError("live mode should require org_id")
    except OrgScopeError:
        pass
    live = get_gbp_client("1")
    assert isinstance(live, LiveGbpClient)
    assert live.org_id == "1"


def test_google_oauth_start_returns_offline_url_with_state(monkeypatch) -> None:
    _auth(monkeypatch)
    _oauth_env(monkeypatch)
    store = _install_store(monkeypatch)
    monkeypatch.setattr("app.main.audit", lambda *args, **kwargs: None)

    response = client.post("/oauth/google/start", headers=AUTH_HEADERS)
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"authorization_url"}
    parsed = urlparse(body["authorization_url"])
    query = parse_qs(parsed.query)
    assert parsed.scheme == "https"
    assert parsed.netloc == "accounts.google.com"
    assert parsed.path == "/o/oauth2/v2/auth"
    assert query["scope"] == ["https://www.googleapis.com/auth/business.manage"]
    assert query["access_type"] == ["offline"]
    assert query["response_type"] == ["code"]
    assert query["state"][0] in store["states"]
    assert "access_token" not in response.text
    assert "refresh_token" not in response.text
    assert "google-client-secret" not in response.text


def test_google_oauth_callback_rejects_state_mismatch(monkeypatch) -> None:
    _oauth_env(monkeypatch)
    _install_store(monkeypatch)
    response = client.get(
        "/oauth/google/callback",
        params={"code": "auth-code", "state": "missing-state"},
    )
    assert response.status_code == 400
    assert "state" in response.json()["detail"].lower()
    assert "access_token" not in response.text


def test_google_oauth_callback_stores_vault_token_without_returning_it(monkeypatch) -> None:
    _auth(monkeypatch)
    _oauth_env(monkeypatch)
    store = _install_store(monkeypatch)
    monkeypatch.setattr("app.main.audit", lambda *args, **kwargs: None)

    start = client.post("/oauth/google/start", headers=AUTH_HEADERS)
    state = parse_qs(urlparse(start.json()["authorization_url"]).query)["state"][0]

    def fake_post(url, data=None, timeout=None):
        assert url == "https://oauth2.googleapis.com/token"
        assert data["grant_type"] == "authorization_code"
        assert data["code"] == "auth-code"
        assert data["client_secret"] == "google-client-secret"
        request = httpx.Request("POST", url)
        return httpx.Response(
            200,
            json={
                "access_token": "live-access-token",
                "refresh_token": "live-refresh-token",
                "expires_in": 3600,
                "token_type": "Bearer",
            },
            request=request,
        )

    monkeypatch.setattr("app.gbp.oauth.httpx.post", fake_post)
    response = client.get(
        "/oauth/google/callback",
        params={"code": "auth-code", "state": state},
    )
    assert response.status_code == 302
    assert response.headers["location"] == "http://127.0.0.1:15173/?gbp=connected"
    assert "live-access-token" not in response.text
    assert "live-refresh-token" not in (response.headers.get("location") or "")
    from app.token_vault import read_token

    stored = json.loads(read_token("1", "google"))
    assert stored["access_token"] == "live-access-token"
    assert stored["refresh_token"] == "live-refresh-token"
    assert store["states"] == {}


def test_expired_token_is_refreshed_before_api_use(monkeypatch) -> None:
    _oauth_env(monkeypatch)
    _install_store(monkeypatch)
    from app.token_vault import save_token

    save_token(
        "1",
        "google",
        json.dumps(
            {
                "access_token": "old-access",
                "refresh_token": "keep-refresh",
                "expires_at": (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat(),
            }
        ),
    )
    calls = []

    def fake_post(url, data=None, timeout=None):
        calls.append(data)
        request = httpx.Request("POST", url)
        return httpx.Response(
            200,
            json={"access_token": "new-access", "expires_in": 3600, "token_type": "Bearer"},
            request=request,
        )

    monkeypatch.setattr("app.gbp.oauth.httpx.post", fake_post)
    token = access_token_for_org("1")
    assert token == "new-access"
    assert calls[0]["grant_type"] == "refresh_token"
    assert calls[0]["refresh_token"] == "keep-refresh"
    from app.token_vault import read_token

    stored = json.loads(read_token("1", "google"))
    assert stored["access_token"] == "new-access"
    assert stored["refresh_token"] == "keep-refresh"


def test_live_gbp_client_uses_official_endpoints(monkeypatch) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        path = request.url.path
        if path.endswith("/accounts"):
            return httpx.Response(200, json={"accounts": [{"name": "accounts/100"}]})
        if path.endswith("/locations") and "mybusinessbusinessinformation" in str(request.url):
            assert request.url.params["readMask"]
            return httpx.Response(
                200,
                json={
                    "locations": [
                        {
                            "name": "locations/55",
                            "title": "Pike Place",
                            "phoneNumbers": {"primaryPhone": "+1-206-555-0102"},
                            "websiteUri": "https://northstar.example/pike",
                            "metadata": {"hasVoiceOfMerchant": True},
                        }
                    ]
                },
            )
        if path.endswith("/locations/55") and request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "name": "locations/55",
                    "title": "Pike Place",
                    "phoneNumbers": {"primaryPhone": "+1-206-555-0102"},
                },
            )
        if path.endswith("/locations/55") and request.method == "PATCH":
            assert request.url.params["updateMask"] == "phoneNumbers"
            assert request.url.params["validateOnly"] == "true"
            return httpx.Response(200, json={})
        if path.endswith("/reviews"):
            return httpx.Response(
                200,
                json={
                    "reviews": [
                        {
                            "name": "locations/55/reviews/r1",
                            "starRating": 5,
                            "comment": "Great coffee",
                            "reviewer": {"displayName": "Jane"},
                            "createTime": "2026-10-01T10:15:30Z",
                        }
                    ]
                },
            )
        if path.endswith(":fetchMultiDailyMetricsTimeSeries"):
            assert "dailyMetrics" in str(request.url)
            return httpx.Response(
                200,
                json={
                    "multiDailyMetricTimeSeries": [
                        {
                            "dailyMetricTimeSeries": [
                                {
                                    "dailyMetric": "WEBSITE_CLICKS",
                                    "timeSeries": {
                                        "datedValues": [
                                            {
                                                "date": {"year": 2026, "month": 12, "day": 1},
                                                "value": "4",
                                            }
                                        ]
                                    },
                                },
                                {
                                    "dailyMetric": "BUSINESS_IMPRESSIONS_MOBILE_MAPS",
                                    "timeSeries": {
                                        "datedValues": [
                                            {
                                                "date": {"year": 2026, "month": 12, "day": 1},
                                                "value": "9",
                                            }
                                        ]
                                    },
                                },
                            ]
                        }
                    ]
                },
            )
        return httpx.Response(404, json={"error": "unexpected"})

    monkeypatch.setattr("app.gbp.live.access_token_for_org", lambda org_id: "live-access")
    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    gbp = LiveGbpClient("1", http_client=http_client)

    locations = gbp.list_locations()
    assert locations[0]["google_name"] == "locations/55"
    assert locations[0]["phone"] == "+1-206-555-0102"
    reviews = gbp.list_reviews("accounts/100/locations/55")
    assert reviews[0]["rating"] == 5
    assert reviews[0]["location_google_name"] == "locations/55"
    metrics = gbp.list_daily_metrics("locations/55", days=1)
    assert {item["metric"] for item in metrics} == {"website_clicks", "impressions"}
    updated = gbp.update_location(
        "locations/55",
        {"phone": "+1-206-555-9999"},
        validate_only=True,
    )
    assert updated["google_name"] == "locations/55"
    urls = [str(request.url) for request in seen]
    assert any("mybusinessaccountmanagement.googleapis.com/v1/accounts" in url for url in urls)
    assert any("mybusinessbusinessinformation.googleapis.com/v1/accounts/100/locations" in url for url in urls)
    assert any("businessprofilereviews.googleapis.com/v1alpha/locations/55/reviews" in url for url in urls)
    assert any(
        "businessprofileperformance.googleapis.com/v1/locations/55:fetchMultiDailyMetricsTimeSeries"
        in url
        for url in urls
    )
    http_client.close()


def test_viewer_cannot_start_google_oauth(monkeypatch) -> None:
    _auth(monkeypatch, role="viewer")
    response = client.post("/oauth/google/start", headers=AUTH_HEADERS)
    assert response.status_code == 403
