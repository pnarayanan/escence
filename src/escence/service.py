"""Shared application service layer used by the CLI and API."""

import json
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from escence import db
from escence.adapters.base import ScanAdapter
from escence.adapters.registry import build_adapter, resolve_tier_config
from escence.config import AppConfig, load_config, load_dotenv
from escence.diff_engine import process_scan
from escence.schemas import (
    Digest,
    InventoryItem,
    ItemStatus,
    ScanRecord,
    ScanRequest,
    ScanResult,
    ScanStatus,
    ScanTier,
    StorageLocation,
    UsageLog,
    today_utc,
    utc_now,
)


class ItemNotFoundError(LookupError):
    """Raised when an inventory item does not exist."""


@dataclass(slots=True)
class ScanOutcome:
    """Result of a completed scan, including persisted state changes."""

    scan_id: str
    raw_response_path: Path
    scan: ScanRecord
    result: ScanResult
    usage: UsageLog
    items: list[InventoryItem]


def _load_config(config_path: str | Path | None = None) -> AppConfig:
    load_dotenv()
    return load_config(config_path)


def _open_db(
    config_path: str | Path | None = None,
) -> tuple[sqlite3.Connection, AppConfig]:
    cfg = _load_config(config_path)
    conn = db.connect(cfg.storage.db_path)
    db.init_db(conn)
    return conn, cfg


def _make_scan_id(now: datetime | None = None) -> str:
    ts = now or datetime.now(UTC)
    return f"scan_{ts.strftime('%Y%m%d_%H%M%S')}"


def _save_raw_json(scans_dir: Path, scan_id: str, raw_response: dict) -> Path:
    out_path = scans_dir / scan_id / "raw_response.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(raw_response, indent=2, ensure_ascii=False) + "\n"
    out_path.write_text(text, encoding="utf-8")
    return out_path


def run_scan(
    video_path: Path,
    *,
    location: StorageLocation,
    tier: ScanTier = ScanTier.ROUTINE,
    provider: str | None = None,
    note: str | None = None,
    config_path: str | Path | None = None,
    adapter: ScanAdapter | None = None,
    on_status: Callable[[str], None] | None = None,
) -> ScanOutcome:
    """Run one video scan, update inventory state, and persist telemetry."""
    if not video_path.is_file():
        raise FileNotFoundError(f"Video file not found: {video_path}")

    cfg = _load_config(config_path)
    tier_cfg = resolve_tier_config(cfg.tiers, cfg.fallbacks, tier, provider)
    active_adapter = adapter or build_adapter(tier_cfg.provider)

    conn = db.connect(cfg.storage.db_path)
    db.init_db(conn)
    scan_id = _make_scan_id()
    record = ScanRecord(
        scan_id=scan_id,
        video_path=str(video_path),
        tier=tier,
        location=location,
        status=ScanStatus.PENDING,
    )
    db.upsert_scan(conn, record)

    try:
        current_items = db.list_items(conn)
        active_items = [
            item
            for item in current_items
            if item.status not in (ItemStatus.CONSUMED, ItemStatus.WASTED)
        ]
        request = ScanRequest(
            scan_id=scan_id,
            video_path=str(video_path),
            location=location,
            tier=tier,
            narration_notes=note,
            inventory_items=active_items,
        )
        if on_status is not None:
            on_status(
                f"[{scan_id}] Uploading and analyzing {video_path} "
                f"with {tier_cfg.provider}/{tier_cfg.model}..."
            )
        output = active_adapter.run_scan(request, tier_cfg)
        raw_path = _save_raw_json(cfg.storage.scans_dir, scan_id, output.raw_response)

        diff = process_scan(
            current_items,
            output.result,
            scan_id,
            location=location,
        )
        combined_warnings = [*output.result.warnings, *diff.warnings]
        result = output.result.model_copy(update={"warnings": combined_warnings})

        completed = record.model_copy(
            update={
                "raw_response_path": str(raw_path),
                "status": ScanStatus.COMPLETED,
                "transcript": output.result.transcript,
                "warnings": combined_warnings,
            }
        )
        db.upsert_scan(conn, completed)
        db.add_usage_log(conn, output.usage)

        for item in diff.items:
            db.upsert_item(conn, item)
    except Exception as exc:
        failed = record.model_copy(update={"status": ScanStatus.FAILED, "error": str(exc)})
        db.upsert_scan(conn, failed)
        raise
    finally:
        conn.close()

    return ScanOutcome(
        scan_id=scan_id,
        raw_response_path=raw_path,
        scan=completed,
        result=result,
        usage=output.usage,
        items=diff.items,
    )


def list_scans(
    limit: int | None = None,
    *,
    config_path: str | Path | None = None,
) -> list[ScanRecord]:
    """Return scans newest-first, optionally truncated to a limit."""
    if limit is not None and limit < 1:
        raise ValueError("limit must be at least 1")
    conn, _ = _open_db(config_path)
    try:
        scans = list(reversed(db.list_scans(conn)))
    finally:
        conn.close()
    return scans[:limit] if limit is not None else scans


def get_scan(
    scan_id: str,
    *,
    config_path: str | Path | None = None,
) -> ScanRecord | None:
    """Fetch one scan metadata record by ID."""
    conn, _ = _open_db(config_path)
    try:
        return db.get_scan(conn, scan_id)
    finally:
        conn.close()


def list_inventory(
    status: ItemStatus | None = None,
    *,
    config_path: str | Path | None = None,
) -> list[InventoryItem]:
    """Return inventory items from SQLite, optionally filtered by status."""
    conn, _ = _open_db(config_path)
    try:
        return db.list_items(conn, status=status)
    finally:
        conn.close()


def resolve_item(
    item_id: str,
    status: ItemStatus,
    *,
    resolved_at: date | None = None,
    config_path: str | Path | None = None,
) -> InventoryItem:
    """Explicitly mark an item CONSUMED or WASTED."""
    if status not in (ItemStatus.CONSUMED, ItemStatus.WASTED):
        raise ValueError("status must be CONSUMED or WASTED")

    conn, _ = _open_db(config_path)
    try:
        item = db.get_item(conn, item_id)
        if item is None:
            raise ItemNotFoundError(item_id)
        updated = item.model_copy(
            update={
                "status": status,
                "resolved_at": resolved_at or today_utc(),
                "updated_at": utc_now(),
            }
        )
        db.upsert_item(conn, updated)
        return updated
    finally:
        conn.close()


def confirm_item(
    item_id: str,
    *,
    config_path: str | Path | None = None,
) -> InventoryItem:
    """Confirm an existing item is still present and reset its miss count."""
    conn, _ = _open_db(config_path)
    try:
        item = db.get_item(conn, item_id)
        if item is None:
            raise ItemNotFoundError(item_id)
        if item.status in (ItemStatus.CONSUMED, ItemStatus.WASTED):
            raise ValueError("Resolved items cannot be confirmed")
        updated = item.model_copy(
            update={
                "status": ItemStatus.PRESENT,
                "missed_scans": 0,
                "updated_at": utc_now(),
            }
        )
        db.upsert_item(conn, updated)
        return updated
    finally:
        conn.close()


def build_digest(
    horizon_days: int = 3,
    *,
    config_path: str | Path | None = None,
    today: date | None = None,
) -> Digest:
    """Build the daily summary of UNSEEN and soon-to-expire items."""
    if horizon_days < 0:
        raise ValueError("horizon_days must be non-negative")

    current_date = today or today_utc()
    conn, _ = _open_db(config_path)
    try:
        items = db.list_items(conn)
    finally:
        conn.close()

    unseen = sorted(
        (item for item in items if item.status is ItemStatus.UNSEEN),
        key=lambda item: item.id,
    )
    cutoff = current_date + timedelta(days=horizon_days)
    expiring_soon = sorted(
        (
            item
            for item in items
            if item.status not in (ItemStatus.CONSUMED, ItemStatus.WASTED)
            and item.expires_at is not None
            and item.expires_at <= cutoff
        ),
        key=lambda item: (item.expires_at or date.max, item.id),
    )
    return Digest(
        as_of=current_date,
        horizon_days=horizon_days,
        unseen=unseen,
        expiring_soon=expiring_soon,
    )


def get_usage(
    scan_id: str | None = None,
    *,
    config_path: str | Path | None = None,
) -> list[UsageLog]:
    """Return persisted provider usage telemetry."""
    conn, _ = _open_db(config_path)
    try:
        return db.list_usage_logs(conn, scan_id=scan_id)
    finally:
        conn.close()
