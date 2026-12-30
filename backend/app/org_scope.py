from typing import Any, Iterable, Mapping


class OrgScopeError(ValueError):
    """Raised when a business query is missing a required org_id filter."""


def require_org_id(org_id: str | None) -> str:
    if org_id is None or not str(org_id).strip():
        raise OrgScopeError("org_id is required for every business query")
    return str(org_id).strip()


def filter_by_org_id(
    rows: Iterable[Mapping[str, Any]],
    org_id: str | None,
) -> list[dict[str, Any]]:
    """Return only rows that belong to the given organization."""
    scoped_org_id = require_org_id(org_id)
    return [dict(row) for row in rows if row.get("org_id") == scoped_org_id]
