"""Offline tests for deterministic inventory state transitions."""

from datetime import date

from escence.diff_engine import process_scan
from escence.schemas import (
    InventoryItem,
    ItemStatus,
    ObservedItem,
    ScanResult,
    StorageLocation,
)

TODAY = date(2026, 12, 25)


def _item(
    item_id: str = "veg_tomato_01",
    *,
    name: str = "Tomatoes",
    category: str = "vegetable",
    storage_location: StorageLocation | None = StorageLocation.FRIDGE,
    status: ItemStatus = ItemStatus.PRESENT,
    missed_scans: int = 0,
) -> InventoryItem:
    return InventoryItem(
        id=item_id,
        name=name,
        category=category,
        storage_location=storage_location,
        status=status,
        missed_scans=missed_scans,
        bought_at=date(2026, 12, 25),
    )


def _milk(storage_location: StorageLocation = StorageLocation.FRIDGE) -> InventoryItem:
    return _item(
        "dairy_milk_01",
        name="Milk",
        category="dairy",
        storage_location=storage_location,
    )


def _result(*observations: ObservedItem) -> ScanResult:
    return ScanResult(scan_id="scan_next", observations=list(observations))


def _observed(item: InventoryItem, **kwargs) -> ObservedItem:
    data = {"item_id": item.id, "name": item.name}
    data.update(kwargs)
    return ObservedItem(**data)


def test_seen_item_resets_misses_updates_expiry_and_moves_location() -> None:
    item = _item(missed_scans=1)
    result = _result(
        ObservedItem(
            item_id=item.id,
            name="Tomatoes",
            observed_expires_at=date(2027, 1, 5),
            location="island",
            seen=True,
        )
    )

    diff = process_scan(
        [item],
        result,
        "scan_next",
        location=StorageLocation.COUNTER,
        today=TODAY,
    )
    updated = diff.items

    assert diff.warnings == []
    assert len(updated) == 1
    assert updated[0].status is ItemStatus.PRESENT
    assert updated[0].missed_scans == 0
    assert updated[0].last_seen_scan_id == "scan_next"
    assert updated[0].expires_at == date(2027, 1, 5)
    assert updated[0].storage_location is StorageLocation.COUNTER
    assert updated[0].position_note == "island"
    assert item.missed_scans == 1
    assert item.storage_location is StorageLocation.FRIDGE


def test_three_misses_in_a_row_stay_unseen() -> None:
    tomato = _item()
    milk = _milk()
    items = [tomato, milk]

    for scan_number in range(1, 4):
        diff = process_scan(
            items,
            _result(_observed(milk, seen=True)),
            f"scan_{scan_number}",
            location=StorageLocation.FRIDGE,
            today=TODAY,
        )
        items = diff.items
        by_id = {item.id: item for item in items}
        assert by_id[tomato.id].status is ItemStatus.UNSEEN
        assert by_id[tomato.id].missed_scans == scan_number
        assert by_id[tomato.id].resolved_at is None
        assert by_id[milk.id].status is ItemStatus.PRESENT
        assert by_id[milk.id].missed_scans == 0


def test_empty_spot_consumes_only_matching_item() -> None:
    tomato = _item()
    milk = _milk()
    result = _result(_observed(tomato, seen=False, empty_spot=True))

    diff = process_scan(
        [tomato, milk],
        result,
        "scan_1",
        location=StorageLocation.FRIDGE,
        today=TODAY,
    )
    by_id = {item.id: item for item in diff.items}

    assert by_id[tomato.id].status is ItemStatus.CONSUMED
    assert by_id[tomato.id].resolved_at == TODAY
    assert by_id[milk.id].status is ItemStatus.UNSEEN
    assert by_id[milk.id].missed_scans == 1


def test_narrated_finish_for_item_in_another_location() -> None:
    tomato = _item()
    result = _result(_observed(tomato, seen=False, narrated_finished=True))

    diff = process_scan(
        [tomato],
        result,
        "scan_1",
        location=StorageLocation.COUNTER,
        today=TODAY,
    )

    assert diff.items[0].status is ItemStatus.CONSUMED
    assert diff.items[0].storage_location is StorageLocation.FRIDGE
    assert diff.items[0].resolved_at == TODAY


def test_unassigned_item_is_not_missed() -> None:
    tomato = _item(storage_location=None)
    milk = _milk()
    result = _result(_observed(milk, seen=True))

    diff = process_scan(
        [tomato, milk],
        result,
        "scan_1",
        location=StorageLocation.FRIDGE,
        today=TODAY,
    )
    by_id = {item.id: item for item in diff.items}

    assert by_id[tomato.id].status is ItemStatus.PRESENT
    assert by_id[tomato.id].missed_scans == 0
    assert by_id[tomato.id].storage_location is None
    assert by_id[milk.id].status is ItemStatus.PRESENT


def test_new_item_gets_preset_expiry_location_and_resolved_items_stable() -> None:
    resolved = _item("veg_spinach_01", name="Spinach", status=ItemStatus.WASTED)
    resolved.resolved_at = date(2026, 12, 24)

    result = _result(
        ObservedItem(
            name="Bananas",
            category="fruit",
            location="countertop",
            seen=True,
        ),
        ObservedItem(name="Ignored", seen=False),
    )
    diff = process_scan(
        [resolved],
        result,
        "scan_1",
        location=StorageLocation.COUNTER,
        today=TODAY,
    )

    by_id = {item.id: item for item in diff.items}
    assert resolved.id in by_id
    assert by_id[resolved.id].status is ItemStatus.WASTED
    assert by_id[resolved.id].resolved_at == date(2026, 12, 24)
    assert "fruit_banana_01" in by_id
    assert by_id["fruit_banana_01"].status is ItemStatus.PRESENT
    assert by_id["fruit_banana_01"].storage_location is StorageLocation.COUNTER
    assert by_id["fruit_banana_01"].position_note == "countertop"
    assert by_id["fruit_banana_01"].storage_tip == "outside_dry"
    assert by_id["fruit_banana_01"].expires_at == date(2027, 1, 1)
    assert "item_ignored_01" not in by_id
    assert diff.warnings == []


def test_new_item_ids_are_deterministic_and_collision_safe() -> None:
    result = _result(
        ObservedItem(name="Tomatoes", category="vegetable", seen=True),
        ObservedItem(name="Tomatoes", category="vegetable", seen=True),
        ObservedItem(name="Bananas", category="produce / fruit", seen=True),
    )

    diff = process_scan(
        [],
        result,
        "scan_1",
        location=StorageLocation.FRIDGE,
        today=TODAY,
    )
    ids = {item.id for item in diff.items}
    assert ids == {"veg_tomato_01", "fruit_banana_01"}

    second = _result(ObservedItem(name="Tomatoes", category="vegetable", seen=True))
    diff = process_scan(
        diff.items,
        second,
        "scan_2",
        location=StorageLocation.FRIDGE,
        today=date(2026, 12, 27),
    )
    assert "veg_tomato_02" in {item.id for item in diff.items}


def test_resolved_or_unknown_item_id_seen_becomes_new_item_with_warning() -> None:
    resolved = _item("veg_spinach_01", name="Spinach", status=ItemStatus.WASTED)
    resolved.resolved_at = date(2026, 12, 24)
    result = _result(
        ObservedItem(item_id=resolved.id, name="Spinach", category="vegetable", seen=True),
        ObservedItem(item_id="ghost_99", name="Bananas", category="fruit", seen=True),
    )

    diff = process_scan(
        [resolved],
        result,
        "scan_1",
        location=StorageLocation.FRIDGE,
        today=TODAY,
    )
    by_id = {item.id: item for item in diff.items}

    assert by_id[resolved.id].status is ItemStatus.WASTED
    assert "veg_spinach_02" in by_id
    assert by_id["veg_spinach_02"].status is ItemStatus.PRESENT
    assert "fruit_banana_01" in by_id
    assert len(diff.warnings) == 2
    assert any(resolved.id in warning for warning in diff.warnings)
    assert any("ghost_99" in warning for warning in diff.warnings)


def test_empty_spot_without_item_id_warns_and_changes_nothing() -> None:
    tomato = _item()
    result = _result(
        ObservedItem(
            item_id=None,
            name="Empty spot",
            seen=False,
            empty_spot=True,
        )
    )

    diff = process_scan(
        [tomato],
        result,
        "scan_1",
        location=StorageLocation.FRIDGE,
        today=TODAY,
    )

    assert diff.items[0].model_dump() == tomato.model_dump()
    assert len(diff.warnings) == 1
    assert "item_id" in diff.warnings[0]


def test_no_usable_observations_leaves_inventory_unchanged_with_warning() -> None:
    tomato = _item()
    result = _result()

    diff = process_scan(
        [tomato],
        result,
        "scan_1",
        location=StorageLocation.FRIDGE,
        today=TODAY,
    )

    assert diff.items[0].model_dump() == tomato.model_dump()
    assert len(diff.warnings) == 1
    assert "No usable observations" in diff.warnings[0]

    unclear = _result(ObservedItem(item_id=None, name="Unclear", seen=False))
    diff = process_scan(
        [tomato],
        unclear,
        "scan_2",
        location=StorageLocation.FRIDGE,
        today=TODAY,
    )
    assert diff.items[0].model_dump() == tomato.model_dump()
    assert len(diff.warnings) == 1
