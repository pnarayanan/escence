"""Offline tests for the Escence SQLite schema and db wrapper."""

import sqlite3
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from escence import db
from escence.schemas import (
    InventoryItem,
    ItemStatus,
    ScanRecord,
    ScanStatus,
    ScanTier,
    StorageLocation,
    UsageLog,
)


@pytest.fixture
def conn() -> sqlite3.Connection:
    connection = db.connect(":memory:")
    db.init_db(connection)
    yield connection
    connection.close()


def test_init_db_is_idempotent_and_creates_parent_dir(tmp_path: Path) -> None:
    db_path = tmp_path / "nested" / "escence.db"
    connection = db.connect(db_path)
    try:
        db.init_db(connection)
        db.init_db(connection)
        tables = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        assert {"scans", "inventory_items", "usage_log"}.issubset(tables)
        assert db_path.exists()
    finally:
        connection.close()


def test_scan_upsert_get_and_list(conn: sqlite3.Connection) -> None:
    created = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
    scan = ScanRecord(
        scan_id="scan_001",
        video_path="data/scans/scan_001/video.mp4",
        tier=ScanTier.ROUTINE,
        location=StorageLocation.FRIDGE,
        status=ScanStatus.PENDING,
        created_at=created,
    )
    db.upsert_scan(conn, scan)
    assert db.get_scan(conn, "scan_001") == scan
    assert db.get_scan(conn, "missing") is None

    updated = scan.model_copy(
        update={
            "raw_response_path": "data/scans/scan_001/raw_response.json",
            "status": ScanStatus.COMPLETED,
            "transcript": "Bought tomatoes and spinach.",
            "warnings": ["audio_unavailable"],
            "created_at": datetime(2026, 12, 25, 12, 0, tzinfo=UTC),
        }
    )
    db.upsert_scan(conn, updated)

    reloaded = db.get_scan(conn, "scan_001")
    assert reloaded is not None
    assert reloaded.status == ScanStatus.COMPLETED
    assert reloaded.warnings == ["audio_unavailable"]
    assert reloaded.created_at == created


def test_inventory_item_expiry_fields_and_wasted_status(conn: sqlite3.Connection) -> None:
    db.upsert_scan(conn, ScanRecord(scan_id="scan_001", video_path="v1.mp4"))
    now = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)

    tomato = InventoryItem(
        id="veg_tomato_01",
        name="Tomatoes",
        category="vegetable",
        storage_location=StorageLocation.COUNTER,
        position_note="counter",
        storage_tip="outside_dry",
        quantity_note="4 whole",
        status=ItemStatus.PRESENT,
        last_seen_scan_id="scan_001",
        bought_at=date(2026, 12, 25),
        expires_at=date(2027, 1, 8),
        created_at=now,
        updated_at=now,
    )
    spinach = InventoryItem(
        id="veg_spinach_01",
        name="Spinach",
        category="vegetable",
        storage_tip="fridge",
        status=ItemStatus.WASTED,
        bought_at=date(2026, 12, 18),
        expires_at=date(2026, 12, 23),
        resolved_at=date(2026, 12, 25),
        created_at=now,
        updated_at=now,
    )
    db.upsert_item(conn, tomato)
    db.upsert_item(conn, spinach)

    assert db.get_item(conn, "veg_tomato_01") == tomato
    assert db.get_item(conn, "veg_spinach_01") == spinach
    assert [i.id for i in db.list_items(conn, status=ItemStatus.WASTED)] == ["veg_spinach_01"]

    prompt_dict = tomato.to_prompt_dict()
    assert prompt_dict["expires_at"] == "2027-01-08"
    assert prompt_dict["storage_location"] == "counter"
    assert prompt_dict["position_note"] == "counter"
    assert "created_at" not in prompt_dict


def test_migrates_old_sqlite_schema_idempotently(tmp_path: Path) -> None:
    db_path = tmp_path / "old.db"
    old_connection = sqlite3.connect(db_path)
    old_connection.executescript(
        """
        CREATE TABLE scans (
            scan_id TEXT PRIMARY KEY,
            video_path TEXT NOT NULL,
            raw_response_path TEXT,
            tier TEXT NOT NULL,
            status TEXT NOT NULL,
            transcript TEXT,
            warnings TEXT NOT NULL DEFAULT '[]',
            error TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE inventory_items (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            category TEXT,
            location TEXT,
            storage_tip TEXT,
            quantity_note TEXT,
            status TEXT NOT NULL,
            missed_scans INTEGER NOT NULL DEFAULT 0,
            last_seen_scan_id TEXT,
            bought_at TEXT NOT NULL,
            expires_at TEXT,
            resolved_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        INSERT INTO inventory_items (
            id, name, location, status, missed_scans, bought_at, created_at, updated_at
        ) VALUES (
            'veg_tomato_01', 'Tomatoes', 'old model location', 'PRESENT', 1,
            '2026-12-20', '2026-12-20T00:00:00+00:00', '2026-12-20T00:00:00+00:00'
        );
        """
    )
    old_connection.commit()
    old_connection.close()

    connection = db.connect(db_path)
    try:
        db.init_db(connection)
        db.init_db(connection)
        item_columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(inventory_items)").fetchall()
        }
        scan_columns = {
            row["name"] for row in connection.execute("PRAGMA table_info(scans)").fetchall()
        }
        assert {"storage_location", "position_note"}.issubset(item_columns)
        assert "location" not in item_columns
        assert "location" in scan_columns

        item = db.get_item(connection, "veg_tomato_01")
        assert item is not None
        assert item.position_note == "old model location"
        assert item.storage_location is None
        assert item.missed_scans == 1
    finally:
        connection.close()


def test_usage_log_and_foreign_key_constraints(conn: sqlite3.Connection) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        db.add_usage_log(
            conn,
            UsageLog(
                scan_id="missing_scan",
                tier=ScanTier.ROUTINE,
                provider="gemini",
                model="gemini-2.5-flash",
                latency_ms=100,
            ),
        )

    db.upsert_scan(conn, ScanRecord(scan_id="scan_001", video_path="v1.mp4"))
    db.upsert_item(
        conn,
        InventoryItem(id="veg_tomato_01", name="Tomatoes", last_seen_scan_id="scan_001"),
    )
    entry = db.add_usage_log(
        conn,
        UsageLog(
            scan_id="scan_001",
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
    assert db.list_usage_logs(conn, scan_id="scan_001") == [entry]

    with conn:
        conn.execute("DELETE FROM scans WHERE scan_id = ?", ("scan_001",))

    item = db.get_item(conn, "veg_tomato_01")
    assert item is not None
    assert item.last_seen_scan_id is None
    assert db.list_usage_logs(conn) == []
