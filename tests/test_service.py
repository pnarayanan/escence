"""Tests for the shared application service layer."""

from datetime import date
from pathlib import Path
from uuid import uuid4

import pytest

from escence import db, service
from escence.adapters.base import AdapterOutput
from escence.schemas import (
    InventoryItem,
    ItemStatus,
    ObservedItem,
    ScanRecord,
    ScanResult,
    ScanStatus,
    ScanTier,
    StorageLocation,
    UsageLog,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = REPO_ROOT / "config.yaml"


def _item(
    label: str,
    *,
    status: ItemStatus = ItemStatus.PRESENT,
    storage_location: StorageLocation = StorageLocation.FRIDGE,
    expires_at: date | None = None,
) -> InventoryItem:
    return InventoryItem(
        id=str(uuid4()),
        label=label,
        name=label,
        storage_location=storage_location,
        status=status,
        bought_at=date(2026, 12, 20),
        expires_at=expires_at,
    )


def test_service_inventory_resolution_and_digest(
    admin_conn,
    make_household,
) -> None:
    household = make_household(house_name="Service household")
    household_id = household["household_id"]
    user_id = household["user_id"]
    spinach = _item("veg_spinach_01", status=ItemStatus.UNSEEN, expires_at=date(2026, 12, 28))
    milk = _item("dairy_milk_01", expires_at=date(2026, 12, 29))
    apple = _item("fruit_apple_01", expires_at=date(2027, 2, 1))
    old = _item(
        "item_old_01",
        status=ItemStatus.CONSUMED,
        expires_at=date(2026, 12, 21),
    )
    for item in (spinach, milk, apple, old):
        db.upsert_item(admin_conn, household_id, item)

    inventory = service.list_inventory(household_id=household_id, config_path=CONFIG_PATH)
    assert {item.label for item in inventory} == {
        "veg_spinach_01",
        "dairy_milk_01",
        "fruit_apple_01",
        "item_old_01",
    }

    unseen = service.list_inventory(
        ItemStatus.UNSEEN,
        household_id=household_id,
        config_path=CONFIG_PATH,
    )
    assert [item.label for item in unseen] == ["veg_spinach_01"]

    digest = service.build_digest(
        horizon_days=3,
        today=date(2026, 12, 27),
        household_id=household_id,
        config_path=CONFIG_PATH,
    )
    assert digest.as_of == date(2026, 12, 27)
    assert [item.label for item in digest.unseen] == ["veg_spinach_01"]
    assert [item.label for item in digest.expiring_soon] == [
        "veg_spinach_01",
        "dairy_milk_01",
    ]

    resolved = service.resolve_item(
        spinach.id,
        ItemStatus.WASTED,
        household_id=household_id,
        user_id=user_id,
        resolved_at=date(2026, 12, 27),
        config_path=CONFIG_PATH,
    )
    assert resolved.status is ItemStatus.WASTED
    assert resolved.resolved_at == date(2026, 12, 27)
    assert resolved.last_user_action_at is not None
    assert (
        service.list_inventory(
            ItemStatus.UNSEEN,
            household_id=household_id,
            config_path=CONFIG_PATH,
        )
        == []
    )

    digest_after = service.build_digest(
        horizon_days=3,
        today=date(2026, 12, 27),
        household_id=household_id,
        config_path=CONFIG_PATH,
    )
    assert digest_after.unseen == []
    assert [item.label for item in digest_after.expiring_soon] == ["dairy_milk_01"]

    with pytest.raises(service.ItemNotFoundError):
        service.resolve_item(
            str(uuid4()),
            ItemStatus.CONSUMED,
            household_id=household_id,
            config_path=CONFIG_PATH,
        )
    with pytest.raises(ValueError):
        service.resolve_item(
            milk.id,
            ItemStatus.PRESENT,
            household_id=household_id,
            config_path=CONFIG_PATH,
        )


def test_service_confirm_item_resets_missed_scans_and_rejects_resolved(
    admin_conn,
    make_household,
) -> None:
    household = make_household(house_name="Confirm household")
    household_id = household["household_id"]
    user_id = household["user_id"]
    spinach = InventoryItem(
        id=str(uuid4()),
        label="veg_spinach_01",
        name="Spinach",
        status=ItemStatus.UNSEEN,
        missed_scans=2,
        bought_at=date(2026, 12, 20),
    )
    apple = _item("fruit_apple_01", status=ItemStatus.CONSUMED)
    db.upsert_item(admin_conn, household_id, spinach)
    db.upsert_item(admin_conn, household_id, apple)

    confirmed = service.confirm_item(
        spinach.id,
        household_id=household_id,
        user_id=user_id,
        config_path=CONFIG_PATH,
    )
    assert confirmed.status is ItemStatus.PRESENT
    assert confirmed.missed_scans == 0
    assert confirmed.last_user_action_at is not None

    with pytest.raises(ValueError):
        service.confirm_item(apple.id, household_id=household_id, config_path=CONFIG_PATH)
    with pytest.raises(service.ItemNotFoundError):
        service.confirm_item(str(uuid4()), household_id=household_id, config_path=CONFIG_PATH)


def test_service_get_usage_filters_by_scan_id(
    admin_conn,
    make_household,
) -> None:
    household = make_household(house_name="Usage household")
    household_id = household["household_id"]
    for scan_id in (str(uuid4()), str(uuid4())):
        db.insert_scan(
            admin_conn,
            household_id,
            ScanRecord(
                scan_id=scan_id,
                video_path="clip.mp4",
                tier=ScanTier.ROUTINE,
                location=StorageLocation.FRIDGE,
                status=ScanStatus.COMPLETED,
            ),
        )
        db.add_usage_log(
            admin_conn,
            household_id,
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
    scans = db.list_scans(admin_conn, household_id)
    target_scan_id = scans[1].scan_id

    assert len(service.get_usage(household_id=household_id, config_path=CONFIG_PATH)) == 2
    filtered = service.get_usage(
        target_scan_id,
        household_id=household_id,
        config_path=CONFIG_PATH,
    )
    assert len(filtered) == 1
    assert filtered[0].scan_id == target_scan_id

    listed = service.list_scans(household_id=household_id, config_path=CONFIG_PATH)
    assert [scan.scan_id for scan in listed] == [scans[1].scan_id, scans[0].scan_id]
    assert [scan.scan_id for scan in service.list_scans(
        1,
        household_id=household_id,
        config_path=CONFIG_PATH,
    )] == [scans[1].scan_id]
    assert service.get_scan(
        scans[0].scan_id,
        household_id=household_id,
        config_path=CONFIG_PATH,
    ).scan_id == scans[0].scan_id
    assert service.get_scan(
        str(uuid4()),
        household_id=household_id,
        config_path=CONFIG_PATH,
    ) is None


class _ResolvingAdapter:
    provider = "fake"

    def __init__(self, household_id: str, user_id: str, item_id: str) -> None:
        self.household_id = household_id
        self.user_id = user_id
        self.item_id = item_id

    def run_scan(self, request, tier_config) -> AdapterOutput:
        service.resolve_item(
            self.item_id,
            ItemStatus.WASTED,
            household_id=self.household_id,
            user_id=self.user_id,
            config_path=CONFIG_PATH,
        )
        result = ScanResult(
            scan_id=request.scan_id,
            observations=[
                ObservedItem(
                    item_id="veg_tomato_01",
                    name="Tomatoes",
                    seen=True,
                )
            ],
        )
        usage = UsageLog(
            scan_id=request.scan_id,
            tier=request.tier,
            provider=self.provider,
            model=tier_config.model,
            latency_ms=10,
        )
        return AdapterOutput(result=result, raw_response={"ok": True}, usage=usage)


def test_user_action_during_scan_wins(
    tmp_path: Path,
    admin_conn,
    make_household,
) -> None:
    household = make_household(house_name="Concurrency household")
    household_id = household["household_id"]
    user_id = household["user_id"]
    tomato = _item("veg_tomato_01")
    db.upsert_item(admin_conn, household_id, tomato)
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"fake-video")

    outcome = service.run_scan(
        video,
        household_id=household_id,
        location=StorageLocation.FRIDGE,
        user_id=user_id,
        config_path=CONFIG_PATH,
        adapter=_ResolvingAdapter(household_id, user_id, tomato.id),
    )

    assert outcome.scan.status is ScanStatus.COMPLETED
    by_id = {item.id: item for item in outcome.items}
    assert by_id[tomato.id].status is ItemStatus.WASTED
    stored = service.list_inventory(household_id=household_id, config_path=CONFIG_PATH)
    assert stored[0].status is ItemStatus.WASTED


def test_scan_id_and_usage_recorded_when_saving_fails(
    tmp_path: Path,
    admin_conn,
    make_household,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    household = make_household(house_name="Atomic household")
    household_id = household["household_id"]
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"fake-video")

    class _NewItemAdapter:
        provider = "fake"

        def run_scan(self, request, tier_config) -> AdapterOutput:
            result = ScanResult(
                scan_id=request.scan_id,
                observations=[ObservedItem(name="Spinach", category="vegetable", seen=True)],
            )
            usage = UsageLog(
                scan_id=request.scan_id,
                tier=request.tier,
                provider=self.provider,
                model=tier_config.model,
                latency_ms=10,
                input_tokens=5,
                output_tokens=2,
            )
            return AdapterOutput(result=result, raw_response={"ok": True}, usage=usage)

    original_upsert = db.upsert_item

    def failing_upsert(conn, household_id_arg, item):
        raise RuntimeError("simulated save failure")

    monkeypatch.setattr(db, "upsert_item", failing_upsert)
    with pytest.raises(RuntimeError, match="simulated save failure"):
        service.run_scan(
            video,
            household_id=household_id,
            location=StorageLocation.FRIDGE,
            config_path=CONFIG_PATH,
            adapter=_NewItemAdapter(),
        )
    monkeypatch.setattr(db, "upsert_item", original_upsert)

    # Usage was recorded as soon as the provider responded; no partial item or
    # completed scan was saved.
    assert len(service.get_usage(household_id=household_id, config_path=CONFIG_PATH)) == 1
    scans = service.list_scans(household_id=household_id, config_path=CONFIG_PATH)
    assert len(scans) == 1
    assert scans[0].status is ScanStatus.FAILED
    assert scans[0].scan_id != ""
    assert service.list_inventory(household_id=household_id, config_path=CONFIG_PATH) == []
