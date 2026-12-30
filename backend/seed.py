"""Make a signed-up user an admin of the test organization."""

from __future__ import annotations

import argparse
import sys

from app.audit import audit
from app.db import get_connection

TEST_ORG_NAME = "Test Organization"


def find_user_id(email: str) -> str | None:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                select id
                from auth.users
                where email = %s
                """,
                (email,),
            )
            row = cur.fetchone()
    return str(row["id"]) if row else None


def get_or_create_test_org() -> int:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                select id
                from public.organizations
                where name = %s
                order by id
                limit 1
                """,
                (TEST_ORG_NAME,),
            )
            row = cur.fetchone()
            if row:
                conn.commit()
                return int(row["id"])

            cur.execute(
                """
                insert into public.organizations (name)
                values (%s)
                returning id
                """,
                (TEST_ORG_NAME,),
            )
            created = cur.fetchone()
        conn.commit()
    return int(created["id"])


def upsert_admin_membership(user_id: str, org_id: int) -> None:
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                insert into public.memberships (user_id, org_id, role)
                values (%s, %s, 'admin')
                on conflict (user_id, org_id)
                do update set role = 'admin'
                """,
                (user_id, org_id),
            )
        conn.commit()


def seed(email: str) -> None:
    user_id = find_user_id(email)
    if not user_id:
        raise SystemExit(
            f"No auth user found for {email}. Sign up in the app first, then rerun the seed."
        )

    org_id = get_or_create_test_org()
    upsert_admin_membership(user_id, org_id)
    audit(org_id, user_id, "seed.admin_membership", {"type": "organization", "id": org_id})
    print(f"Seeded {email} as admin of organization {org_id} ({TEST_ORG_NAME}).")


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed a test organization admin.")
    parser.add_argument("--email", required=True, help="Email of the signed-up user")
    args = parser.parse_args()
    seed(args.email)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        raise
