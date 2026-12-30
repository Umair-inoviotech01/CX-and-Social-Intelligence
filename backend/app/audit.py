from typing import Any

from psycopg.types.json import Jsonb

from app.db import get_connection
from app.org_scope import require_org_id


def audit(org_id: str | int, user_id: str, action: str, target: Any) -> None:
    """Write an org-scoped audit log entry."""
    scoped_org_id = require_org_id(str(org_id) if org_id is not None else None)
    resource_type = None
    resource_id = None
    metadata: dict[str, Any] = {}

    if isinstance(target, dict):
        resource_type = target.get("type")
        if target.get("id") is not None:
            resource_id = str(target["id"])
        metadata = {key: value for key, value in target.items() if key not in {"type", "id"}}
    elif target is not None:
        resource_id = str(target)

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                insert into public.audit_logs (
                    org_id, actor_user_id, action, resource_type, resource_id, metadata
                )
                values (%s, %s, %s, %s, %s, %s::jsonb)
                """,
                (
                    scoped_org_id,
                    user_id,
                    action,
                    resource_type,
                    resource_id,
                    Jsonb(metadata),
                ),
            )
        conn.commit()
