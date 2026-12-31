"""Seed the local development user, household, membership, and locations."""

import argparse
from uuid import UUID

import psycopg

from escence import db
from escence.config import load_dotenv
from escence.context import LOCAL_HOUSEHOLD_ID, LOCAL_USER_ID, RequestContext
from escence.schemas import StorageKind, StorageLocation


def seed_local(conn: psycopg.Connection | None = None) -> RequestContext:
    """Ensure the deterministic local user/household/locations exist."""
    if conn is None:
        load_dotenv()
    owns_connection = conn is None
    active_conn = conn or db.connect_admin()
    try:
        with active_conn.transaction():
            active_conn.execute(
                """
                INSERT INTO users (id, email, name)
                VALUES (%s, %s, %s)
                ON CONFLICT (id) DO NOTHING
                """,
                (UUID(LOCAL_USER_ID), "local@escence.app", "Local user"),
            )
            active_conn.execute(
                """
                INSERT INTO households (id, name, timezone)
                VALUES (%s, %s, %s)
                ON CONFLICT (id) DO NOTHING
                """,
                (UUID(LOCAL_HOUSEHOLD_ID), "Local household", "UTC"),
            )
            active_conn.execute(
                """
                INSERT INTO memberships (household_id, user_id, role)
                VALUES (%s, %s, 'owner')
                ON CONFLICT (household_id, user_id) DO NOTHING
                """,
                (UUID(LOCAL_HOUSEHOLD_ID), UUID(LOCAL_USER_ID)),
            )
            for location in StorageLocation:
                active_conn.execute(
                    """
                    INSERT INTO locations (household_id, name, kind)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (household_id, name) DO NOTHING
                    """,
                    (
                        UUID(LOCAL_HOUSEHOLD_ID),
                        location.value,
                        StorageKind(location.value).value,
                    ),
                )
    finally:
        if owns_connection:
            active_conn.close()
    return RequestContext(
        household_id=LOCAL_HOUSEHOLD_ID,
        user_id=LOCAL_USER_ID,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Seed local Escence data")
    parser.parse_args(argv)
    context = seed_local()
    print(f"local household: {context.household_id}")
    print(f"local user: {context.user_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
