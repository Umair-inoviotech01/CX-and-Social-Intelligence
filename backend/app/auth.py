from dataclasses import dataclass
from typing import Any, Callable

import httpx
from fastapi import Depends, Header, HTTPException

from app.config import get_settings
from app.db import get_connection
from app.org_scope import OrgScopeError, require_org_id


@dataclass(frozen=True)
class AuthUser:
    id: str
    email: str | None


@dataclass(frozen=True)
class AuthContext:
    user: AuthUser
    org_id: str
    role: str


def verify_access_token(token: str) -> AuthUser:
    settings = get_settings()
    if not settings.supabase_url or not settings.supabase_secret_key:
        raise HTTPException(status_code=500, detail="Supabase auth is not configured")

    try:
        response = httpx.get(
            f"{settings.supabase_url.rstrip('/')}/auth/v1/user",
            headers={
                "Authorization": f"Bearer {token}",
                "apikey": settings.supabase_secret_key,
            },
            timeout=10.0,
        )
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=401, detail="Invalid access token") from exc

    if response.status_code != 200:
        raise HTTPException(status_code=401, detail="Invalid access token")

    payload = response.json()
    user_id = payload.get("id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid access token")
    return AuthUser(id=str(user_id), email=payload.get("email"))


def get_bearer_token(authorization: str | None = Header(default=None)) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Missing access token")
    token = authorization.split(" ", 1)[1].strip()
    if not token:
        raise HTTPException(status_code=401, detail="Missing access token")
    return token


def get_current_user(token: str = Depends(get_bearer_token)) -> AuthUser:
    return verify_access_token(token)


def get_membership(user_id: str, org_id: str) -> dict[str, Any] | None:
    scoped_org_id = require_org_id(org_id)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                select user_id, org_id, role
                from public.memberships
                where user_id = %s
                  and org_id = %s
                """,
                (user_id, scoped_org_id),
            )
            return cur.fetchone()


def list_memberships(user_id: str) -> list[dict[str, Any]]:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                select m.org_id, m.role, o.name
                from public.memberships m
                join public.organizations o on o.id = m.org_id
                where m.user_id = %s
                order by m.org_id
                """,
                (user_id,),
            )
            return list(cur.fetchall())


def require(*roles: str) -> Callable[..., AuthContext]:
    allowed = tuple(roles)

    def dependency(
        user: AuthUser = Depends(get_current_user),
        x_org_id: str | None = Header(default=None, alias="X-Org-Id"),
    ) -> AuthContext:
        try:
            org_id = require_org_id(x_org_id)
        except OrgScopeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        membership = get_membership(user.id, org_id)
        if membership is None:
            raise HTTPException(status_code=403, detail="Not a member of this organization")

        role = str(membership["role"])
        if allowed and role not in allowed:
            raise HTTPException(status_code=403, detail="Insufficient role")
        return AuthContext(user=user, org_id=org_id, role=role)

    return dependency
