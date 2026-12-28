"""Tests for the shared application service layer."""

from datetime import date
from pathlib import Path

import pytest

from escence import db, service
from escence.schemas import (
    InventoryItem,
    ItemStatus,
    ScanRecord,
    ScanStatus,
    ScanTier,
    UsageLog,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = REPO_ROOT / "config.yaml"


def _configure_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    db_path = tmp_path / "escence.db"
    monkeypatch.setenv("ESCENCE_DB_PATH", str(db_path))
    monkeypatch.setenv("ESCENCE_SCANS_DIR", str(tmp_path / "scans"))
    conn = db.connect(db_path)
    db.init_db(conn)
    conn.close()
    return db_path


def test_service_inventory_resolution_and_digest(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = _configure_db(tmp_path, monkeypatch)
    conn = db.connect(db_path)
    items = [
        InventoryItem(
            id="veg_spinach_01",
            name="Spinach",
            status=ItemStatus.UNSEEN,
            missed_scans=1,
            bought_at=date(2026, 12, 20),
            expires_at=date(2026, 12, 28),
        ),
        InventoryItem(
            id="dairy_milk_01",
            name="Milk",
            status=ItemStatus.PRESENT,
            bought_at=date(2026, 12, 22),
            expires_at=date(2026, 12, 29),
        ),
        InventoryItem(
            id="fruit_apple_01",
            name="Apple",
            status=ItemStatus.PRESENT,
            bought_at=date(2026, 12, 20),
            expires_at=date(2027, 2, 1),
        ),
        InventoryItem(
            id="item_old_01",
            name="Old item",
            status=ItemStatus.CONSUMED,
            bought_at=date(2026, 12, 1),
            expires_at=date(2026, 12, 21),
            resolved_at=date(2026, 12, 20),
        ),
    ]
    for item in items:
        db.upsert_item(conn, item)
    conn.close()

    inventory = service.list_inventory(config_path=CONFIG_PATH)
    assert {item.id for item in inventory} == {item.id for item in items}

    unseen = service.list_inventory(ItemStatus.UNSEEN, config_path=CONFIG_PATH)
    assert [item.id for item in unseen] == ["veg_spinach_01"]

    digest = service.build_digest(
        horizon_days=3,
        today=date(2026, 12, 27),
        config_path=CONFIG_PATH,
    )
    assert digest.as_of == date(2026, 12, 27)
    assert digest.horizon_days == 3
    assert [item.id for item in digest.unseen] == ["veg_spinach_01"]
    assert [item.id for item in digest.expiring_soon] == [
        "veg_spinach_01",
        "dairy_milk_01",
    ]

    resolved = service.resolve_item(
        "veg_spinach_01",
        ItemStatus.WASTED,
        resolved_at=date(2026, 12, 27),
        config_path=CONFIG_PATH,
    )
    assert resolved.status is ItemStatus.WASTED
    assert resolved.resolved_at == date(2026, 12, 27)
    assert service.list_inventory(ItemStatus.UNSEEN, config_path=CONFIG_PATH) == []

    digest_after = service.build_digest(
        horizon_days=3,
        today=date(2026, 12, 27),
        config_path=CONFIG_PATH,
    )
    assert digest_after.unseen == []
    assert [item.id for item in digest_after.expiring_soon] == ["dairy_milk_01"]

    with pytest.raises(service.ItemNotFoundError):
        service.resolve_item("missing_item", ItemStatus.CONSUMED, config_path=CONFIG_PATH)
    with pytest.raises(ValueError):
        service.resolve_item("dairy_milk_01", ItemStatus.PRESENT, config_path=CONFIG_PATH)


def test_service_confirm_item_resets_missed_scans_and_rejects_resolved(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = _configure_db(tmp_path, monkeypatch)
    conn = db.connect(db_path)
    db.upsert_item(
        conn,
        InventoryItem(
            id="veg_spinach_01",
            name="Spinach",
            status=ItemStatus.UNSEEN,
            missed_scans=2,
            bought_at=date(2026, 12, 20),
        ),
    )
    db.upsert_item(
        conn,
        InventoryItem(
            id="fruit_apple_01",
            name="Apple",
            status=ItemStatus.CONSUMED,
            bought_at=date(2026, 12, 20),
            resolved_at=date(2026, 12, 25),
        ),
    )
    conn.close()

    confirmed = service.confirm_item("veg_spinach_01", config_path=CONFIG_PATH)
    assert confirmed.status is ItemStatus.PRESENT
    assert confirmed.missed_scans == 0

    with pytest.raises(ValueError):
        service.confirm_item("fruit_apple_01", config_path=CONFIG_PATH)
    with pytest.raises(service.ItemNotFoundError):
        service.confirm_item("missing_item", config_path=CONFIG_PATH)


def test_service_get_usage_filters_by_scan_id(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_path = _configure_db(tmp_path, monkeypatch)
    conn = db.connect(db_path)
    for scan_id in ("scan_1", "scan_2"):
        db.upsert_scan(
            conn,
            ScanRecord(
                scan_id=scan_id,
                video_path="clip.mp4",
                tier=ScanTier.ROUTINE,
                status=ScanStatus.COMPLETED,
            ),
        )
        db.add_usage_log(
            conn,
            UsageLog(
                scan_id=scan_id,
                tier=ScanTier.ROUTINE,
                provider="gemini",
                model="gemini-3.5-flash-lite",
                latency_ms=100,
                input_tokens=10,
                output_tokens=5,
            ),
        )
    conn.close()

    assert len(service.get_usage(config_path=CONFIG_PATH)) == 2
    filtered = service.get_usage("scan_2", config_path=CONFIG_PATH)
    assert len(filtered) == 1
    assert filtered[0].scan_id == "scan_2"

    scans = service.list_scans(config_path=CONFIG_PATH)
    assert [scan.scan_id for scan in scans] == ["scan_2", "scan_1"]
    assert [scan.scan_id for scan in service.list_scans(1, config_path=CONFIG_PATH)] == [
        "scan_2"
    ]
    assert service.get_scan("scan_1", config_path=CONFIG_PATH).scan_id == "scan_1"
    assert service.get_scan("missing", config_path=CONFIG_PATH) is None
