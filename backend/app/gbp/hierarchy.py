from typing import Any

from fastapi import HTTPException

from app.db import get_connection
from app.org_scope import require_org_id

LOCATION_COLUMNS = (
    "id, org_id, google_name, parent_id, level, title, address, phone, website, "
    "hours, category, description, lat, lng, verified, created_at, updated_at"
)


def fetch_org_locations(cur: Any, org_id: str) -> list[dict[str, Any]]:
    cur.execute(
        f"""
        select {LOCATION_COLUMNS}
        from public.locations
        where org_id = %s
        order by id
        """,
        (org_id,),
    )
    return [dict(row) for row in cur.fetchall()]


def descendant_location_ids(
    cur: Any,
    *,
    org_id: str,
    location_id: int,
) -> list[int]:
    cur.execute(
        """
        select id
        from public.locations
        where id = %s
          and org_id = %s
        """,
        (location_id, org_id),
    )
    if cur.fetchone() is None:
        raise HTTPException(status_code=404, detail="Location not found")

    cur.execute(
        """
        with recursive tree as (
            select id
            from public.locations
            where id = %s
              and org_id = %s
            union all
            select child.id
            from public.locations child
            join tree parent
              on child.parent_id = parent.id
            where child.org_id = %s
        )
        select id
        from tree
        order by id
        """,
        (location_id, org_id, org_id),
    )
    return [int(row["id"]) for row in cur.fetchall()]


def build_location_tree(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    nodes = []
    by_id: dict[int, dict[str, Any]] = {}
    for row in rows:
        node = dict(row)
        node["children"] = []
        by_id[int(node["id"])] = node
        nodes.append(node)

    roots: list[dict[str, Any]] = []
    for node in nodes:
        parent_id = node.get("parent_id")
        if parent_id is not None and int(parent_id) in by_id:
            by_id[int(parent_id)]["children"].append(node)
        else:
            roots.append(node)
    return roots


def list_location_tree(*, org_id: str) -> dict[str, Any]:
    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            rows = fetch_org_locations(cur, scoped_org_id)
    return {
        "org_id": scoped_org_id,
        "sample": True,
        "tree": build_location_tree(rows),
        "locations": rows,
    }
