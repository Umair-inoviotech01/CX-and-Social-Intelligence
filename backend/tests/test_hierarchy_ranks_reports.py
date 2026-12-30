from fastapi.testclient import TestClient

from app.auth import AuthUser
from app.gbp.hierarchy import build_location_tree
from app.main import app
from app.ranks.mock import MockRankProvider
from app.reports import reports_csv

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


def test_build_location_tree_nests_brand_region_store() -> None:
    tree = build_location_tree(
        [
            {"id": 1, "parent_id": None, "level": "brand", "title": "Northstar Coffee"},
            {"id": 2, "parent_id": 1, "level": "region", "title": "Northstar Coffee Seattle"},
            {"id": 3, "parent_id": 2, "level": "store", "title": "Northstar Coffee Pike Place"},
        ]
    )
    assert len(tree) == 1
    assert tree[0]["level"] == "brand"
    assert tree[0]["children"][0]["level"] == "region"
    assert tree[0]["children"][0]["children"][0]["level"] == "store"


def test_location_tree_is_org_scoped(monkeypatch) -> None:
    _auth(monkeypatch, role="viewer")
    captured = {}

    def fake_tree(*, org_id):
        captured["org_id"] = org_id
        return {"org_id": org_id, "sample": True, "tree": [], "locations": []}

    monkeypatch.setattr("app.main.list_location_tree", fake_tree)
    response = client.get("/locations/tree", headers=AUTH_HEADERS)
    assert response.status_code == 200
    assert captured["org_id"] == "1"
    assert response.json()["sample"] is True


def test_mock_rank_provider_returns_sample_rank() -> None:
    provider = MockRankProvider()
    first = provider.check_rank(
        keyword="coffee near me",
        lat=47.6097,
        lng=-122.3331,
        location_title="Northstar Coffee",
    )
    second = provider.check_rank(
        keyword="coffee near me",
        lat=47.6097,
        lng=-122.3331,
        location_title="Northstar Coffee",
    )
    assert first["source"] == "mock"
    assert first["rank"] == second["rank"]
    assert 1 <= first["rank"] <= 10


def test_viewer_cannot_import_or_check_ranks(monkeypatch) -> None:
    _auth(monkeypatch, role="viewer")
    check = client.post("/ranks/check", headers=AUTH_HEADERS, json={"location_id": 1})
    imported = client.post(
        "/ranks/import",
        headers=AUTH_HEADERS,
        json={
            "location_id": 1,
            "csv": "keyword,lat,lng,rank,date\ncoffee,47.6,-122.3,3,2026-12-29\n",
        },
    )
    assert check.status_code == 403
    assert imported.status_code == 403


def test_rank_csv_requires_expected_columns(monkeypatch) -> None:
    _auth(monkeypatch, role="manager")
    response = client.post(
        "/ranks/import",
        headers=AUTH_HEADERS,
        json={"location_id": 1, "csv": "name,score\ncoffee,1\n"},
    )
    assert response.status_code == 400
    assert "keyword, lat, lng, rank, date" in response.json()["detail"]


def test_rank_import_passes_org_and_csv(monkeypatch) -> None:
    _auth(monkeypatch, role="manager")
    captured = {}

    def fake_import(**kwargs):
        captured.update(kwargs)
        return {"org_id": kwargs["org_id"], "inserted": 1, "results": [], "source": "csv"}

    monkeypatch.setattr("app.main.import_rank_csv", fake_import)
    response = client.post(
        "/ranks/import",
        headers=AUTH_HEADERS,
        json={
            "location_id": 3,
            "csv": "keyword,lat,lng,rank,date\nespresso,47.61,-122.33,2,2026-12-30\n",
        },
    )
    assert response.status_code == 200
    assert captured["org_id"] == "1"
    assert captured["location_id"] == 3
    assert "espresso" in captured["csv_text"]


def test_reports_are_org_scoped_and_csv_has_columns(monkeypatch) -> None:
    _auth(monkeypatch, role="viewer")
    captured = {}

    def fake_reports(**kwargs):
        captured.update(kwargs)
        return {
            "org_id": kwargs["org_id"],
            "sample": True,
            "reports": [
                {
                    "location_id": 1,
                    "title": "Northstar Coffee",
                    "level": "brand",
                    "parent_id": None,
                    "rating": 4.2,
                    "review_count": 20,
                    "reply_rate": 0.25,
                    "impressions": 100,
                    "calls": 10,
                    "website_clicks": 8,
                    "average_rank": 3.5,
                }
            ],
        }

    monkeypatch.setattr("app.main.build_location_reports", fake_reports)
    listing = client.get("/reports?from=2026-12-01&to=2026-12-29", headers=AUTH_HEADERS)
    assert listing.status_code == 200
    assert captured["org_id"] == "1"
    assert captured["date_from"] == "2026-12-01"
    assert listing.json()["reports"][0]["reply_rate"] == 0.25
    export = client.get("/reports.csv", headers=AUTH_HEADERS)
    assert export.status_code == 200
    assert "average_rank" in export.text
    assert "Northstar Coffee" in export.text
    csv_text = reports_csv(fake_reports(org_id="1", date_from=None, date_to=None))
    assert csv_text.splitlines()[0].startswith("location_id,title,level")
