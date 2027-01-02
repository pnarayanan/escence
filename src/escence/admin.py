"""Operator CLI commands for bootstrap and household invites."""

import argparse
import os

from escence import auth, db
from escence.config import load_dotenv


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Escence operator commands")
    sub = parser.add_subparsers(dest="command", required=True)

    invite_parser = sub.add_parser("create-invite", help="Create an invite")
    invite_parser.add_argument(
        "--email",
        default=None,
        help="Invitee email address (optional for --kind review)",
    )
    invite_parser.add_argument(
        "--kind",
        choices=["new_household", "join_household", "review"],
        default="new_household",
    )
    invite_parser.add_argument(
        "--household-id",
        default=None,
        help="Required for join_household invites",
    )
    invite_parser.add_argument(
        "--ttl-days",
        type=int,
        default=None,
        help="Invite lifetime in days (default: 7, or 30 for review invites)",
    )
    args = parser.parse_args(argv)

    if args.command == "create-invite":
        if not args.email and args.kind != "review":
            parser.error("--email is required for this invite kind")
        email = args.email or "app-review@escence.local"
        ttl_days = args.ttl_days or (30 if args.kind == "review" else 7)
        if ttl_days < 1:
            parser.error("--ttl-days must be at least 1")
        conn = db.connect_admin()
        try:
            token = auth.create_invite(
                conn,
                email=email,
                kind=args.kind,
                household_id=args.household_id,
                ttl_days=ttl_days,
            )
        finally:
            conn.close()
        origin = os.environ.get("ESCENCE_APP_ORIGIN", "http://127.0.0.1:8000").rstrip("/")
        print(f"{origin}/auth/login?invite={token}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
