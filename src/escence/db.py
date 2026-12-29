"""Plain sqlite3 wrapper for Escence (no ORM in V1)."""

import json
import sqlite3
from importlib.resources import files
from pathlib import Path

from escence.schemas import InventoryItem, ItemStatus, ScanRecord, UsageLog


def load_schema_sql() -> str:
    """Load the bundled schema.sql definition."""
    return files("escence").joinpath("schema.sql").read_text(encoding="utf-8")


def connect(db_path: str | Path) -> sqlite3.Connection:
    """Open a SQLite connection with row access and foreign keys enabled."""
    if db_path != ":memory:":
        path = Path(db_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        target: str | Path = path
    else:
        target = ":memory:"

    conn = sqlite3.connect(target)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    """Create tables/indexes and apply small idempotent SQLite migrations."""
    conn.executescript(load_schema_sql())
    migrate_db(conn)
    conn.execute("PRAGMA foreign_keys = ON;")


def migrate_db(conn: sqlite3.Connection) -> None:
    """Apply the small M1 schema migration to existing local databases."""
    tables = {
        row["name"]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
    }
    with conn:
        if "inventory_items" in tables:
            item_columns = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(inventory_items)").fetchall()
            }
            if "location" in item_columns and "position_note" not in item_columns:
                conn.execute(
                    "ALTER TABLE inventory_items RENAME COLUMN location TO position_note"
                )
            if "storage_location" not in item_columns:
                conn.execute("ALTER TABLE inventory_items ADD COLUMN storage_location TEXT")
        if "scans" in tables:
            scan_columns = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(scans)").fetchall()
            }
            if "location" not in scan_columns:
                conn.execute("ALTER TABLE scans ADD COLUMN location TEXT")


def _row_to_scan(row: sqlite3.Row) -> ScanRecord:
    return ScanRecord(
        scan_id=row["scan_id"],
        video_path=row["video_path"],
        raw_response_path=row["raw_response_path"],
        tier=row["tier"],
        location=row["location"],
        status=row["status"],
        transcript=row["transcript"],
        warnings=json.loads(row["warnings"]),
        error=row["error"],
        created_at=row["created_at"],
    )


def _row_to_item(row: sqlite3.Row) -> InventoryItem:
    return InventoryItem(
        id=row["id"],
        name=row["name"],
        category=row["category"],
        storage_location=row["storage_location"],
        position_note=row["position_note"],
        storage_tip=row["storage_tip"],
        quantity_note=row["quantity_note"],
        status=row["status"],
        missed_scans=row["missed_scans"],
        last_seen_scan_id=row["last_seen_scan_id"],
        bought_at=row["bought_at"],
        expires_at=row["expires_at"],
        resolved_at=row["resolved_at"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_usage_log(row: sqlite3.Row) -> UsageLog:
    return UsageLog(
        id=row["id"],
        scan_id=row["scan_id"],
        tier=row["tier"],
        provider=row["provider"],
        model=row["model"],
        latency_ms=row["latency_ms"],
        input_tokens=row["input_tokens"],
        output_tokens=row["output_tokens"],
        reasoning_tokens=row["reasoning_tokens"],
        video_fps_effective=row["video_fps_effective"],
        frames_processed=row["frames_processed"],
        estimated_cost_usd=row["estimated_cost_usd"],
        warnings=json.loads(row["warnings"]),
        created_at=row["created_at"],
    )


def upsert_scan(conn: sqlite3.Connection, scan: ScanRecord) -> ScanRecord:
    """Insert or update a scan metadata record."""
    with conn:
        conn.execute(
            """
            INSERT INTO scans (
                scan_id, video_path, raw_response_path, tier, location, status,
                transcript, warnings, error, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(scan_id) DO UPDATE SET
                video_path = excluded.video_path,
                raw_response_path = excluded.raw_response_path,
                tier = excluded.tier,
                location = excluded.location,
                status = excluded.status,
                transcript = excluded.transcript,
                warnings = excluded.warnings,
                error = excluded.error
            """,
            (
                scan.scan_id,
                scan.video_path,
                scan.raw_response_path,
                scan.tier.value,
                scan.location.value if scan.location else None,
                scan.status.value,
                scan.transcript,
                json.dumps(scan.warnings),
                scan.error,
                scan.created_at.isoformat(),
            ),
        )
    return scan


def get_scan(conn: sqlite3.Connection, scan_id: str) -> ScanRecord | None:
    """Fetch a single scan by scan_id."""
    row = conn.execute("SELECT * FROM scans WHERE scan_id = ?", (scan_id,)).fetchone()
    return _row_to_scan(row) if row else None


def list_scans(conn: sqlite3.Connection) -> list[ScanRecord]:
    """List scans ordered oldest to newest."""
    rows = conn.execute("SELECT * FROM scans ORDER BY created_at ASC, scan_id ASC").fetchall()
    return [_row_to_scan(row) for row in rows]


def upsert_item(conn: sqlite3.Connection, item: InventoryItem) -> InventoryItem:
    """Insert or update an inventory item."""
    with conn:
        conn.execute(
            """
            INSERT INTO inventory_items (
                id, name, category, storage_location, position_note, storage_tip,
                quantity_note, status, missed_scans, last_seen_scan_id, bought_at,
                expires_at, resolved_at, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name = excluded.name,
                category = excluded.category,
                storage_location = excluded.storage_location,
                position_note = excluded.position_note,
                storage_tip = excluded.storage_tip,
                quantity_note = excluded.quantity_note,
                status = excluded.status,
                missed_scans = excluded.missed_scans,
                last_seen_scan_id = excluded.last_seen_scan_id,
                bought_at = excluded.bought_at,
                expires_at = excluded.expires_at,
                resolved_at = excluded.resolved_at,
                updated_at = excluded.updated_at
            """,
            (
                item.id,
                item.name,
                item.category,
                item.storage_location.value if item.storage_location else None,
                item.position_note,
                item.storage_tip,
                item.quantity_note,
                item.status.value,
                item.missed_scans,
                item.last_seen_scan_id,
                item.bought_at.isoformat(),
                item.expires_at.isoformat() if item.expires_at else None,
                item.resolved_at.isoformat() if item.resolved_at else None,
                item.created_at.isoformat(),
                item.updated_at.isoformat(),
            ),
        )
    return item


def get_item(conn: sqlite3.Connection, item_id: str) -> InventoryItem | None:
    """Fetch a single inventory item by deterministic ID."""
    row = conn.execute("SELECT * FROM inventory_items WHERE id = ?", (item_id,)).fetchone()
    return _row_to_item(row) if row else None


def list_items(
    conn: sqlite3.Connection, *, status: ItemStatus | None = None
) -> list[InventoryItem]:
    """List inventory items, optionally filtered by status."""
    if status is None:
        rows = conn.execute("SELECT * FROM inventory_items ORDER BY id ASC").fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM inventory_items WHERE status = ? ORDER BY id ASC",
            (status.value,),
        ).fetchall()
    return [_row_to_item(row) for row in rows]


def add_usage_log(conn: sqlite3.Connection, entry: UsageLog) -> UsageLog:
    """Append a telemetry row to usage_log and return it with its assigned ID."""
    with conn:
        cursor = conn.execute(
            """
            INSERT INTO usage_log (
                scan_id, tier, provider, model, latency_ms,
                input_tokens, output_tokens, reasoning_tokens,
                video_fps_effective, frames_processed, estimated_cost_usd,
                warnings, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                entry.scan_id,
                entry.tier.value,
                entry.provider,
                entry.model,
                entry.latency_ms,
                entry.input_tokens,
                entry.output_tokens,
                entry.reasoning_tokens,
                entry.video_fps_effective,
                entry.frames_processed,
                entry.estimated_cost_usd,
                json.dumps(entry.warnings),
                entry.created_at.isoformat(),
            ),
        )
    return entry.model_copy(update={"id": cursor.lastrowid})


def list_usage_logs(conn: sqlite3.Connection, *, scan_id: str | None = None) -> list[UsageLog]:
    """List usage_log rows, optionally filtered by scan_id."""
    if scan_id is None:
        rows = conn.execute("SELECT * FROM usage_log ORDER BY id ASC").fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM usage_log WHERE scan_id = ? ORDER BY id ASC",
            (scan_id,),
        ).fetchall()
    return [_row_to_usage_log(row) for row in rows]
