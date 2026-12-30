import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.org_scope import OrgScopeError, filter_by_org_id, require_org_id

client = TestClient(app)

ROWS = [
    {"id": "1", "org_id": "org_a", "label": "alpha"},
    {"id": "2", "org_id": "org_b", "label": "beta"},
    {"id": "3", "org_id": "org_a", "label": "gamma"},
]


def test_require_org_id_rejects_missing_values() -> None:
    with pytest.raises(OrgScopeError):
        require_org_id(None)
    with pytest.raises(OrgScopeError):
        require_org_id("")
    with pytest.raises(OrgScopeError):
        require_org_id("   ")


def test_filter_by_org_id_returns_only_matching_rows() -> None:
    records = filter_by_org_id(ROWS, "org_a")
    assert [row["id"] for row in records] == ["1", "3"]
    assert all(row["org_id"] == "org_a" for row in records)


def test_filter_by_org_id_requires_org_id() -> None:
    with pytest.raises(OrgScopeError):
        filter_by_org_id(ROWS, None)


def test_records_endpoint_requires_org_id() -> None:
    response = client.get("/api/records")
    assert response.status_code == 400
    assert "org_id" in response.json()["detail"]


def test_records_endpoint_filters_by_org_id() -> None:
    response = client.get("/api/records", params={"org_id": "org_a"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["org_id"] == "org_a"
    assert payload["records"] == [{"id": "1", "org_id": "org_a", "label": "alpha"}]
