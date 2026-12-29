"""Shared Postgres test fixtures."""

import os
from uuid import uuid4

import pytest

os.environ.setdefault(
    "DATABASE_URL",
    "postgresql://escence_app:escence_app_dev@localhost:5433/escence_test",
)
os.environ.setdefault(
    "MIGRATION_DATABASE_URL",
    "postgresql://escence_migrator:escence_migrator_dev@localhost:5433/escence_test",
)

from escence import db  # noqa: E402
from escence.migrate import run_migrations  # noqa: E402
from escence.schemas import StorageLocation  # noqa: E402
from escence.seed import seed_local  # noqa: E402

TABLES = (
    "item_events",
    "usage_log",
    "jobs",
    "items",
    "scans",
    "locations",
    "memberships",
    "households",
    "users",
)


@pytest.fixture(scope="session", autouse=True)
def _migrate_test_database() -> None:
    run_migrations(os.environ["MIGRATION_DATABASE_URL"])


@pytest.fixture(autouse=True)
def _clean_database() -> None:
    conn = db.connect_admin()
    try:
        with conn.transaction():
            conn.execute(f"TRUNCATE {', '.join(TABLES)} RESTART IDENTITY CASCADE")
        seed_local(conn)
    finally:
        conn.close()


@pytest.fixture
def admin_conn():
    conn = db.connect_admin()
    yield conn
    conn.close()


@pytest.fixture
def app_conn():
    conn = db.connect()
    yield conn
    conn.close()


@pytest.fixture
def make_household(admin_conn):
    """Create a household with owner, user, and the four standard locations."""

    def _make(*, house_name: str = "Test household", email: str | None = None) -> dict:
        user_id = str(uuid4())
        household_id = str(uuid4())
        user_email = email or f"{user_id}@example.com"
        with admin_conn.transaction():
            admin_conn.execute(
                "INSERT INTO users (id, email, name) VALUES (%s, %s, %s)",
                (user_id, user_email, house_name + " user"),
            )
            admin_conn.execute(
                "INSERT INTO households (id, name) VALUES (%s, %s)",
                (household_id, house_name),
            )
            admin_conn.execute(
                """
                INSERT INTO memberships (household_id, user_id, role)
                VALUES (%s, %s, 'owner')
                """,
                (household_id, user_id),
            )
            location_ids: dict[str, str] = {}
            for location in StorageLocation:
                row = admin_conn.execute(
                    """
                    INSERT INTO locations (household_id, name)
                    VALUES (%s, %s)
                    RETURNING id
                    """,
                    (household_id, location.value),
                ).fetchone()
                location_ids[location.value] = str(row["id"])
        return {
            "household_id": household_id,
            "user_id": user_id,
            "locations": location_ids,
        }

    return _make
