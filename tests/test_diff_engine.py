"""Offline tests for deterministic inventory state transitions."""

from datetime import date

from escence.diff_engine import process_scan
from escence.schemas import InventoryItem, ItemStatus, ObservedItem, ScanResult


def _item(item_id: str = "veg_tomato_01") -> InventoryItem:
    return InventoryItem(
        id=item_id,
        name="Tomatoes",
        category="vegetable",
        status=ItemStatus.PRESENT,
        bought_at=date(2026, 12, 25),
    )


def _result(*observations: ObservedItem) -> ScanResult:
    return ScanResult(scan_id="scan_next", observations=list(observations))


def test_seen_item_resets_missed_scans_and_updates_label_expiry() -> None:
    item = _item()
    item.missed_scans = 1
    result = _result(
        ObservedItem(
            item_id=item.id,
            name="Tomatoes",
            observed_expires_at=date(2027, 1, 5),
            location="counter",
        )
    )

    updated = process_scan([item], result, "scan_next")

    assert len(updated) == 1
    assert updated[0].status is ItemStatus.PRESENT
    assert updated[0].missed_scans == 0
    assert updated[0].last_seen_scan_id == "scan_next"
    assert updated[0].expires_at == date(2027, 1, 5)
    assert updated[0].location == "counter"
    assert item.missed_scans == 1


def test_first_miss_is_unseen_and_second_is_consumed() -> None:
    item = _item()

    first = process_scan([item], _result(), "scan_1")
    assert first[0].status is ItemStatus.UNSEEN
    assert first[0].missed_scans == 1

    second = process_scan(first, _result(), "scan_2")
    assert second[0].status is ItemStatus.CONSUMED
    assert second[0].missed_scans == 2
    assert second[0].resolved_at is not None


def test_empty_spot_and_narrated_finish_resolve_missing_items() -> None:
    item = _item()

    result = _result(ObservedItem(item_id=item.id, name="Tomatoes", empty_spot=True))
    updated = process_scan([item], result, "scan_1")
    assert updated[0].status is ItemStatus.CONSUMED

    narrated = _result(
        ObservedItem(
            item_id=item.id,
            name="Tomatoes",
            seen=False,
            narrated_finished=True,
        )
    )
    updated = process_scan([_item()], narrated, "scan_2")
    assert updated[0].status is ItemStatus.CONSUMED


def test_new_item_gets_preset_expiry_and_existing_resolved_items_are_stable() -> None:
    resolved = _item("veg_spinach_01")
    resolved.name = "Spinach"
    resolved.status = ItemStatus.WASTED
    resolved.resolved_at = date(2026, 12, 24)

    result = _result(
        ObservedItem(name="Bananas", category="fruit", seen=True),
        ObservedItem(name="Ignored", seen=False),
    )
    updated = process_scan([resolved], result, "scan_1", today=date(2026, 12, 25))

    by_id = {item.id: item for item in updated}
    assert resolved.id in by_id
    assert by_id[resolved.id].status is ItemStatus.WASTED
    assert by_id[resolved.id].resolved_at == date(2026, 12, 24)
    assert "fruit_banana_01" in by_id
    assert by_id["fruit_banana_01"].status is ItemStatus.PRESENT
    assert by_id["fruit_banana_01"].storage_tip == "outside_dry"
    assert by_id["fruit_banana_01"].expires_at == date(2027, 1, 1)
    assert "item_ignored_01" not in by_id


def test_new_item_ids_are_deterministic_and_collision_safe() -> None:
    result = _result(
        ObservedItem(name="Tomatoes", category="vegetable", seen=True),
        ObservedItem(name="Tomatoes", category="vegetable", seen=True),
        ObservedItem(name="Bananas", category="produce / fruit", seen=True),
    )

    updated = process_scan([], result, "scan_1", today=date(2026, 12, 25))
    ids = {item.id for item in updated}
    assert ids == {"veg_tomato_01", "fruit_banana_01"}

    second = _result(ObservedItem(name="Tomatoes", category="vegetable", seen=True))
    updated = process_scan(updated, second, "scan_2", today=date(2026, 12, 27))
    assert "veg_tomato_02" in {item.id for item in updated}
