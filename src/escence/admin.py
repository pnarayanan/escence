"""Operator CLI commands for bootstrap and household invites."""

import argparse
import os

from escence import auth, db
from escence.config import load_dotenv


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Escence operator commands")
    sub = parser.add_subparsers(dest="command", required=True)

    invite_parser = sub.add_parser("create-invite", help="Create a single-use invite")
    invite_parser.add_argument("--email", required=True, help="Invitee email address")
    invite_parser.add_argument(
        "--kind",
        choices=["new_household", "join_household"],
        default="new_household",
    )
    invite_parser.add_argument(
        "--household-id",
        default=None,
        help="Required for join_household invites",
    )
    args = parser.parse_args(argv)

    if args.command == "create-invite":
        conn = db.connect_admin()
        try:
            token = auth.create_invite(
                conn,
                email=args.email,
                kind=args.kind,
                household_id=args.household_id,
            )
        finally:
            conn.close()
        origin = os.environ.get("ESCENCE_APP_ORIGIN", "http://127.0.0.1:8000").rstrip("/")
        print(f"{origin}/auth/login?invite={token}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
