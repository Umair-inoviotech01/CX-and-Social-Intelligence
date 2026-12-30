import pytest

from app.org_scope import OrgScopeError, filter_by_org_id, require_org_id

ROWS = [
    {"id": "1", "org_id": "1", "label": "alpha"},
    {"id": "2", "org_id": "2", "label": "beta"},
    {"id": "3", "org_id": "1", "label": "gamma"},
]


def test_require_org_id_rejects_missing_values() -> None:
    with pytest.raises(OrgScopeError):
        require_org_id(None)
    with pytest.raises(OrgScopeError):
        require_org_id("")
    with pytest.raises(OrgScopeError):
        require_org_id("   ")


def test_filter_by_org_id_returns_only_matching_rows() -> None:
    records = filter_by_org_id(ROWS, "1")
    assert [row["id"] for row in records] == ["1", "3"]
    assert all(row["org_id"] == "1" for row in records)


def test_filter_by_org_id_requires_org_id() -> None:
    with pytest.raises(OrgScopeError):
        filter_by_org_id(ROWS, None)
