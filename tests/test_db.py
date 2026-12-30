"""Postgres data-layer tests: CRUD, constraints, and household isolation."""

import os
from datetime import UTC, date, datetime
from urllib.parse import urlparse
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql

from escence import db
from escence.migrate import ensure_app_role, run_migrations
from escence.schemas import (
    InventoryItem,
    ItemStatus,
    ScanRecord,
    ScanStatus,
    ScanTier,
    StorageLocation,
    UsageLog,
)


def test_migrations_are_idempotent(admin_conn: psycopg.Connection) -> None:
    assert run_migrations(os.environ["MIGRATION_DATABASE_URL"]) == []
    applied = admin_conn.execute("SELECT count(*) AS count FROM schema_migrations").fetchone()
    assert applied["count"] >= 1


def test_custom_location_round_trips(
    app_conn: psycopg.Connection,
    admin_conn: psycopg.Connection,
    make_household,
) -> None:
    household = make_household(house_name="Custom locations")
    household_id = household["household_id"]
    with admin_conn.transaction():
        admin_conn.execute(
            "INSERT INTO locations (household_id, name) VALUES (%s, %s)",
            (household_id, "garage_freezer"),
        )

    with db.household_transaction(app_conn, household_id, household["user_id"]):
        assert "garage_freezer" in db.list_locations(app_conn, household_id)
        item = InventoryItem(
            id=str(uuid4()),
            label="frozen_peas_01",
            name="Frozen peas",
            storage_location=StorageLocation("Garage Freezer"),
        )
        db.upsert_item(app_conn, household_id, item)
        fetched = db.get_item(app_conn, household_id, item.id)
        assert fetched is not None
        assert fetched.storage_location == "garage_freezer"
        assert fetched.storage_location.value == "garage_freezer"

        scan_id = str(uuid4())
        scan = ScanRecord(
            scan_id=scan_id,
            video_path="garage.mp4",
            location=StorageLocation("garage_freezer"),
        )
        db.insert_scan(app_conn, household_id, scan)
        fetched_scan = db.get_scan(app_conn, household_id, scan_id)
        assert fetched_scan is not None
        assert fetched_scan.location == "garage_freezer"


def test_scan_insert_update_get_and_list(
    app_conn: psycopg.Connection,
    make_household,
) -> None:
    household = make_household(house_name="Household scans")
    household_id = household["household_id"]
    scan_id = str(uuid4())
    now = datetime.now(UTC)
    scan = ScanRecord(
        scan_id=scan_id,
        video_path="data/scans/video.mp4",
        tier=ScanTier.ROUTINE,
        location=StorageLocation.FRIDGE,
        status=ScanStatus.PROCESSING,
        created_at=now,
        updated_at=now,
    )

    with db.household_transaction(app_conn, household_id, household["user_id"]):
        db.insert_scan(app_conn, household_id, scan)
        with pytest.raises(psycopg.errors.UniqueViolation):
            with app_conn.transaction():
                db.insert_scan(app_conn, household_id, scan)

        fetched = db.get_scan(app_conn, household_id, scan_id)
        assert fetched is not None
        assert fetched.scan_id == scan_id
        assert fetched.location is StorageLocation.FRIDGE

        updated = scan.model_copy(
            update={
                "status": ScanStatus.COMPLETED,
                "warnings": ["audio_unavailable"],
                "raw_response_path": "data/scans/raw.json",
            }
        )
        db.update_scan(app_conn, household_id, updated)
        assert db.get_scan(app_conn, household_id, scan_id).status is ScanStatus.COMPLETED
        assert [item.scan_id for item in db.list_scans(app_conn, household_id)] == [scan_id]


def test_inventory_item_crud_and_prompt_fields(
    app_conn: psycopg.Connection,
    make_household,
) -> None:
    household = make_household(house_name="Household items")
    household_id = household["household_id"]
    now = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
    tomato = InventoryItem(
        id=str(uuid4()),
        label="veg_tomato_01",
        name="Tomatoes",
        category="vegetable",
        storage_location=StorageLocation.COUNTER,
        position_note="counter",
        storage_tip="outside_dry",
        quantity_note="4 whole",
        status=ItemStatus.PRESENT,
        missed_scans=1,
        bought_at=date(2026, 12, 25),
        expires_at=date(2027, 1, 8),
        last_user_action_at=now,
        created_at=now,
        updated_at=now,
    )
    spinach = InventoryItem(
        id=str(uuid4()),
        label="veg_spinach_01",
        name="Spinach",
        category="vegetable",
        storage_location=StorageLocation.FRIDGE,
        storage_tip="fridge",
        status=ItemStatus.WASTED,
        bought_at=date(2026, 12, 18),
        expires_at=date(2026, 12, 23),
        resolved_at=date(2026, 12, 25),
        created_at=now,
        updated_at=now,
    )

    with db.household_transaction(app_conn, household_id, household["user_id"]):
        db.upsert_item(app_conn, household_id, tomato)
        db.upsert_item(app_conn, household_id, spinach)

        assert db.get_item(app_conn, household_id, tomato.id) == tomato
        assert db.get_item(app_conn, household_id, spinach.id) == spinach
        wasted = db.list_items(app_conn, household_id, status=ItemStatus.WASTED)
        assert [item.label for item in wasted] == ["veg_spinach_01"]

        prompt_dict = tomato.to_prompt_dict()
        assert prompt_dict["id"] == "veg_tomato_01"
        assert prompt_dict["label"] == "veg_tomato_01"
        assert prompt_dict["storage_location"] == "counter"
        assert prompt_dict["expires_at"] == "2027-01-08"
        assert "created_at" not in prompt_dict


def test_usage_log_and_scan_foreign_key(
    app_conn: psycopg.Connection,
    make_household,
) -> None:
    household = make_household(house_name="Household usage")
    household_id = household["household_id"]

    with db.household_transaction(app_conn, household_id, household["user_id"]):
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            with app_conn.transaction():
                db.add_usage_log(
                    app_conn,
                    household_id,
                    UsageLog(
                        scan_id=str(uuid4()),
                        tier=ScanTier.ROUTINE,
                        provider="gemini",
                        model="gemini-2.5-flash",
                        latency_ms=100,
                    ),
                )

        scan_id = str(uuid4())
        db.insert_scan(
            app_conn,
            household_id,
            ScanRecord(
                scan_id=scan_id,
                video_path="v1.mp4",
                location=StorageLocation.FRIDGE,
            ),
        )
        entry = db.add_usage_log(
            app_conn,
            household_id,
            UsageLog(
                scan_id=scan_id,
                tier=ScanTier.ROUTINE,
                provider="gemini",
                model="gemini-2.5-flash",
                latency_ms=1400,
                input_tokens=1100,
                output_tokens=150,
                video_fps_effective=1.0,
                frames_processed=10,
                estimated_cost_usd=0.002,
            ),
        )
        assert entry.id is not None
        assert db.list_usage_logs(app_conn, household_id, scan_id=scan_id) == [entry]


def test_ensure_app_role_creates_and_updates_restricted_role(
    admin_conn: psycopg.Connection,
) -> None:
    role_name = f"escence_role_test_{uuid4().hex[:8]}"
    try:
        assert ensure_app_role(admin_conn, role_name=role_name, password="first-pass")
        row = admin_conn.execute(
            """
            SELECT rolcanlogin, rolsuper, rolcreaterole, rolbypassrls
            FROM pg_roles
            WHERE rolname = %s
            """,
            (role_name,),
        ).fetchone()
        assert row["rolcanlogin"] is True
        assert row["rolsuper"] is False
        assert row["rolcreaterole"] is False
        assert row["rolbypassrls"] is False

        assert ensure_app_role(admin_conn, role_name=role_name, password="second-pass")
    finally:
        admin_conn.execute(
            sql.SQL("REVOKE CONNECT ON DATABASE {} FROM {}").format(
                sql.Identifier(admin_conn.info.dbname),
                sql.Identifier(role_name),
            )
        )
        admin_conn.execute(
            sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role_name))
        )


def test_db_connect_falls_back_to_pg_env_vars(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    parsed = urlparse(os.environ["DATABASE_URL"])
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("PGPASSWORD", raising=False)
    monkeypatch.setenv("PGHOST", parsed.hostname or "localhost")
    monkeypatch.setenv("PGPORT", str(parsed.port or 5432))
    monkeypatch.setenv("PGDATABASE", parsed.path.lstrip("/"))
    monkeypatch.setenv("PGUSER", parsed.username or "escence_app")
    monkeypatch.setenv("ESCENCE_APP_DB_PASSWORD", parsed.password or "")

    conn = db.connect()
    try:
        assert conn.execute("SELECT 1 AS ok").fetchone()["ok"] == 1
    finally:
        conn.close()


def test_household_rls_isolation(
    app_conn: psycopg.Connection,
    admin_conn: psycopg.Connection,
    make_household,
) -> None:
    house_a = make_household(house_name="Household A")
    house_b = make_household(house_name="Household B")

    def insert_item(household: dict, label: str) -> InventoryItem:
        item = InventoryItem(
            id=str(uuid4()),
            label=label,
            name=label,
            storage_location=StorageLocation.FRIDGE,
        )
        db.upsert_item(admin_conn, household["household_id"], item)
        return item

    item_a = insert_item(house_a, "a_item")
    item_b = insert_item(house_b, "b_item")

    with db.household_transaction(app_conn, house_a["household_id"], house_a["user_id"]):
        assert db.get_item(app_conn, house_a["household_id"], item_a.id) == item_a
        assert db.get_item(app_conn, house_a["household_id"], item_b.id) is None
        assert [item.label for item in db.list_items(app_conn, house_a["household_id"])] == [
            "a_item"
        ]
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with app_conn.transaction():
                app_conn.execute(
                    """
                    INSERT INTO items (
                        id, household_id, location_id, label, name, status
                    )
                    VALUES (%s, %s, %s, 'b_item_2', 'B item 2', 'PRESENT')
                    """,
                    (
                        str(uuid4()),
                        house_b["household_id"],
                        house_b["locations"]["fridge"],
                    ),
                )

    with app_conn.transaction():
        visible = app_conn.execute("SELECT count(*) AS count FROM items").fetchone()
        assert visible["count"] == 0
