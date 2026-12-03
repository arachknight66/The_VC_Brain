#!/usr/bin/env python3
"""Create the first invited organization and its named administrator."""
from __future__ import annotations

import argparse
import os
import re
import uuid


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True, help="Organization display name")
    parser.add_argument("--admin-email", required=True, help="Google account email for the initial admin")
    parser.add_argument("--organization-id", help="Optional stable organization id; defaults to a UUID")
    parser.add_argument("--region", default="eu-central-1", help="Default private data region")
    args = parser.parse_args()

    name = args.name.strip()
    email = args.admin_email.strip().lower()
    organization_id = (args.organization_id or str(uuid.uuid4())).strip()
    if not name or len(name) > 200:
        parser.error("--name must contain 1 to 200 characters")
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        parser.error("--admin-email must be a valid email address")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", organization_id):
        parser.error("--organization-id contains unsupported characters")
    if args.region != "eu-central-1":
        parser.error("The pilot defaults to Frankfurt (eu-central-1); add an explicit region policy before changing it")

    database_url = os.getenv("VC_BRAIN_BOOTSTRAP_DATABASE_URL", "").strip()
    if not database_url:
        parser.error("Set VC_BRAIN_BOOTSTRAP_DATABASE_URL to a privileged, one-time bootstrap connection")
    try:
        import psycopg
    except ImportError as exc:
        parser.error("Install requirements.txt, including psycopg[binary]")
        raise exc

    user_id = f"user:{email}"
    with psycopg.connect(database_url, connect_timeout=10) as connection:
        privilege = connection.execute(
            "SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user"
        ).fetchone()
        if not privilege or not privilege[0]:
            parser.error("Bootstrap connection must be a dedicated superuser or BYPASSRLS operator")
        with connection.transaction():
            exists = connection.execute(
                "SELECT 1 FROM vc_organizations WHERE id = %s", (organization_id,)
            ).fetchone()
            if exists:
                parser.error("Organization id already exists; bootstrap is create-only")
            connection.execute(
                "INSERT INTO vc_organizations (id, name, region) VALUES (%s, %s, %s)",
                (organization_id, name, args.region),
            )
            connection.execute(
                "INSERT INTO vc_users (id, email, display_name) VALUES (%s, %s, %s)",
                (user_id, email, email.split("@", 1)[0]),
            )
            connection.execute(
                "INSERT INTO vc_memberships (id, organization_id, user_id, role) VALUES (%s, %s, %s, 'admin')",
                (f"{organization_id}:{user_id}", organization_id, user_id),
            )
            connection.execute(
                "INSERT INTO vc_organization_budgets (organization_id, spending_enabled) VALUES (%s, false)",
                (organization_id,),
            )
            connection.execute(
                "INSERT INTO vc_audit_events (id, organization_id, actor_user_id, action, metadata) "
                "VALUES (%s, %s, %s, 'bootstrapped organization', jsonb_build_object('region', %s::text))",
                (str(uuid.uuid4()), organization_id, user_id, args.region),
            )
    print(f"Created organization {organization_id!r} with initial admin {email!r}; provider spending is disabled.")
    print("Remove or revoke the bootstrap database credential after this one-time operation.")


if __name__ == "__main__":
    main()
