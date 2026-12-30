from fastapi.testclient import TestClient

from app.auth import AuthUser
from app.gbp.listings import compare_listing_fields, listing_recommendations
from app.main import app

client = TestClient(app)
AUTH_HEADERS = {"Authorization": "Bearer valid", "X-Org-Id": "1"}


def _auth(monkeypatch, role: str = "manager") -> None:
    monkeypatch.setattr(
        "app.auth.verify_access_token",
        lambda token: AuthUser(id="user-1", email="user@example.com"),
    )
    monkeypatch.setattr(
        "app.auth.get_membership",
        lambda user_id, org_id: {"user_id": user_id, "org_id": org_id, "role": role},
    )


def test_recommendations_cover_mismatch_missing_short_and_hours() -> None:
    master = {
        "title": "Northstar Coffee",
        "address": None,
        "phone": "+1-206-555-0100",
        "website": "https://northstar.example",
        "hours": {},
        "category": "Coffee shop",
        "description": "Too short",
        "lat": 47.6,
        "lng": -122.3,
    }
    google = {
        "title": "Northstar Coffee Pike Place",
        "address": "1912 Pike Place, Seattle, WA",
        "phone": "+1-206-555-0100",
        "website": "https://northstar.example",
        "hours": {"mon_sun": "06:30-19:00"},
        "category": "Coffee shop",
        "description": "Pike Place store.",
        "lat": 47.6,
        "lng": -122.3,
    }
    codes = {(item["field"], item["code"]) for item in listing_recommendations(master, google)}
    assert ("title", "mismatch") in codes
    assert ("address", "missing_field") in codes
    assert ("description", "short_description") in codes
    assert ("hours", "missing_hours") in codes
    fields = {row["field"]: row for row in compare_listing_fields(master, google)}
    assert fields["title"]["match"] is False
    assert fields["phone"]["match"] is True
    assert fields["address"]["missing"] is True


def test_listing_writes_reject_viewer(monkeypatch) -> None:
    _auth(monkeypatch, role="viewer")
    update = client.put(
        "/listings/3/master",
        headers=AUTH_HEADERS,
        json={"title": "Northstar Coffee Pike Place"},
    )
    draft = client.post(
        "/listings/3/changes",
        headers=AUTH_HEADERS,
        json={"fields": ["title"]},
    )
    assert update.status_code == 403
    assert draft.status_code == 403


def test_master_update_and_draft_are_org_scoped_and_audited(monkeypatch) -> None:
    _auth(monkeypatch, role="agent")
    audited = []
    captured = {}

    def fake_update(**kwargs):
        captured["update"] = kwargs
        return {"id": 11, "org_id": kwargs["org_id"], "location_id": kwargs["location_id"]}

    def fake_draft(**kwargs):
        captured["draft"] = kwargs
        return {
            "id": 22,
            "org_id": kwargs["org_id"],
            "location_id": kwargs["location_id"],
            "status": "draft",
            "mask": ",".join(kwargs["fields"]),
        }

    monkeypatch.setattr("app.main.update_master_listing", fake_update)
    monkeypatch.setattr("app.main.create_listing_change_draft", fake_draft)
    monkeypatch.setattr(
        "app.main.audit",
        lambda org_id, user_id, action, target: audited.append(
            (org_id, user_id, action, target)
        ),
    )

    update = client.put(
        "/listings/3/master",
        headers=AUTH_HEADERS,
        json={
            "title": "Pike Place Master",
            "description": "A longer neighborhood coffee description.",
            "hours": {"mon_sun": "07:00-18:00"},
        },
    )
    draft = client.post(
        "/listings/3/changes",
        headers=AUTH_HEADERS,
        json={"fields": ["title", "hours"]},
    )
    assert update.status_code == 200
    assert captured["update"]["org_id"] == "1"
    assert captured["update"]["location_id"] == 3
    assert draft.status_code == 200
    assert draft.json()["status"] == "draft"
    assert captured["draft"]["fields"] == ["title", "hours"]
    assert captured["draft"]["user_id"] == "user-1"
    assert audited == [
        (
            "1",
            "user-1",
            "listing.master_update",
            {"type": "location", "id": 3, "master_id": 11},
        ),
        (
            "1",
            "user-1",
            "listing.change_draft",
            {"type": "listing_change", "id": 22, "location_id": 3},
        ),
    ]


def test_listing_comparison_passes_org_and_location(monkeypatch) -> None:
    _auth(monkeypatch, role="viewer")
    captured = {}

    def fake_compare(**kwargs):
        captured.update(kwargs)
        return {
            "org_id": kwargs["org_id"],
            "location_id": kwargs["location_id"],
            "fields": [],
            "recommendations": [],
        }

    monkeypatch.setattr("app.main.get_listing_comparison", fake_compare)
    response = client.get("/listings/3", headers=AUTH_HEADERS)
    assert response.status_code == 200
    assert captured == {"org_id": "1", "location_id": 3}
