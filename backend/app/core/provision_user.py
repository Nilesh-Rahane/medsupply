"""Secure CLI utility for provisioning MedSupply operator/admin accounts (no hardcoded credentials)."""

import argparse
import getpass
import sys

from app.core.auth import UserRole
from app.core.database import db_manager
from app.models.user import UserCreate
from app.services.auth_service import AuthService


def main() -> int:
    parser = argparse.ArgumentParser(description="Provision a MedSupply user account securely.")
    parser.add_argument("--username", required=True)
    parser.add_argument("--email", required=True)
    parser.add_argument("--full-name", default="")
    parser.add_argument("--role", choices=[r.value for r in UserRole], default=UserRole.VIEWER.value)
    parser.add_argument("--facilities", nargs="*", default=[])
    args = parser.parse_args()

    password = getpass.getpass("Enter password (min 10 chars): ")
    confirm = getpass.getpass("Confirm password: ")
    if password != confirm:
        print("Error: passwords do not match.", file=sys.stderr)
        return 1

    db = db_manager.get_db()
    user = AuthService(db).create_user(
        UserCreate(
            username=args.username,
            email=args.email,
            full_name=args.full_name,
            role=UserRole(args.role),
            allowed_facility_ids=args.facilities,
            password=password,
        )
    )
    print(f"Provisioned user '{user.username}' with role '{user.role.value}' (actor_id={user.actor_id}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
