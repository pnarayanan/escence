"""Tests for Step 2: automatic inventory updates, undo, and shopping list."""

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest

from escence import db, service
from escence.diff_engine import process_scan
from escence.schemas import (
    ExpirySource,
    InventoryItem,
    ItemAmountLeft,
    ItemStatus,
    ObservedItem,
    ResolvedBy,
    ScanRecord,
    ScanResult,
    ShoppingStatus,
    StorageKind,
    StorageLocation,
)

TODAY = date(2026, 12, 25)
NOW = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
KINDS = {
    "fridge": StorageKind.FRIDGE,
    "freezer": StorageKind.FREEZER,
    "pantry": StorageKind.PANTRY,
    "counter": StorageKind.COUNTER,
}


def _item(
    label: str = "dairy_milk_01",
    *,
    name: str = "Milk",
    location: StorageLocation = StorageLocation.FRIDGE,
    status: ItemStatus = ItemStatus.PRESENT,
    expires_at: date | None = None,
    expiry_source: ExpirySource | None = None,
    amount_left: ItemAmountLeft = ItemAmountLeft.UNKNOWN,
    missed_scans: int = 0,
    last_missed_at: datetime | None = None,
    identified: bool = True,
) -> InventoryItem:
    return InventoryItem(
        id=str(uuid4()),
        label=label,
        name=name,
        storage_location=location,
        status=status,
        missed_scans=missed_scans,
        last_missed_at=last_missed_at,
        bought_at=TODAY,
        expires_at=expires_at,
        expiry_source=expiry_source,
        amount_left=amount_left,
        identified=identified,
    )


def _seen(*observations: ObservedItem) -> ScanResult:
    return ScanResult(scan_id="scan", observations=list(observations))


def test_forgotten_id_matches_unique_same_food_in_location() -> None:
    milk = _item()
    almond = _item("snack_almond_01", name="Almonds", location=StorageLocation.PANTRY)
    cashew = _item("snack_cashew_01", name="Cashews", location=StorageLocation.PANTRY)
    result = _seen(
        ObservedItem(item_id=None, name="Milk", seen=True),
        ObservedItem(item_id=None, name="Almond", seen=True),
    )
    diff = process_scan(
        [milk, almond, cashew],
        result,
        "scan_1",
        location=StorageLocation.PANTRY,
        today=TODAY,
        now=NOW,
    )
    # Milk is in the fridge, so a pantry scan creates a separate pantry item;
    # the existing fridge milk stays untouched.
    labels = {item.label for item in diff.items}
    assert "dairy_milk_01" in labels
    assert "item_milk_01" in labels
    assert "snack_almond_01" in labels
    assert "snack_cashew_01" in labels
    milk_after = next(item for item in diff.items if item.label == "dairy_milk_01")
    assert milk_after.last_seen_scan_id is None
    assert milk_after.storage_location == StorageLocation.FRIDGE
    almond_after = next(item for item in diff.items if item.label == "snack_almond_01")
    assert almond_after.last_seen_scan_id == "scan_1"

    fridge_diff = process_scan(
        [milk],
        _seen(ObservedItem(item_id=None, name="Milk", seen=True)),
        "scan_fridge",
        location=StorageLocation.FRIDGE,
        today=TODAY,
        now=NOW,
    )
    assert [item.label for item in fridge_diff.items] == ["dairy_milk_01"]


def test_forgotten_id_does_not_guess_when_two_matches_exist() -> None:
    milk1 = _item("dairy_milk_01", name="Milk")
    milk2 = _item("dairy_milk_02", name="Milk")
    diff = process_scan(
        [milk1, milk2],
        _seen(ObservedItem(item_id=None, name="Milk", seen=True)),
        "scan_1",
        location=StorageLocation.FRIDGE,
        today=TODAY,
        now=NOW,
    )
    # Two candidates are ambiguous, so neither existing item is silently claimed
    # and the observation becomes a new item.
    existing = [item for item in diff.items if item.label in {"dairy_milk_01", "dairy_milk_02"}]
    assert all(item.last_seen_scan_id is None for item in existing)
    assert len(diff.items) == 3


def test_partial_scan_does_not_mark_anything_missing() -> None:
    items = [
        _item("a", name="Spinach"),
        _item("b", name="Milk"),
        _item("c", name="Eggs"),
        _item("d", name="Yogurt"),
    ]
    diff = process_scan(
        items,
        _seen(ObservedItem(item_id="a", name="Spinach", seen=True)),
        "scan_partial",
        location=StorageLocation.FRIDGE,
        today=TODAY,
        now=NOW,
    )
    by_label = {item.label: item for item in diff.items}
    assert by_label["a"].status is ItemStatus.PRESENT
    for label in ("b", "c", "d"):
        assert by_label[label].missed_scans == 0
        assert by_label[label].last_missed_at is None
        assert by_label[label].status is ItemStatus.PRESENT
    assert any("Partial view" in warning for warning in diff.warnings)


def test_two_good_misses_twelve_hours_apart_mark_fridge_item_consumed() -> None:
    milk = _item()
    other = _item("b", name="Eggs")
    # First good scan misses milk (one item seen out of two -> not partial).
    first = process_scan(
        [milk, other],
        _seen(ObservedItem(item_id="b", name="Eggs", seen=True)),
        "scan_1",
        location=StorageLocation.FRIDGE,
        today=TODAY,
        now=NOW,
    )
    missed = next(item for item in first.items if item.label == "dairy_milk_01")
    assert missed.status is ItemStatus.UNSEEN
    assert missed.missed_scans == 1
    assert missed.resolved_by is None

    # One hour later: too soon, nothing advances.
    too_soon = process_scan(
        first.items,
        _seen(ObservedItem(item_id="b", name="Eggs", seen=True)),
        "scan_2",
        location=StorageLocation.FRIDGE,
        today=TODAY,
        now=NOW + timedelta(hours=1),
    )
    missed = next(item for item in too_soon.items if item.label == "dairy_milk_01")
    assert missed.missed_scans == 1
    assert missed.status is ItemStatus.UNSEEN

    # 12+ hours after the last counted miss: second good miss auto-consumes.
    second = process_scan(
        too_soon.items,
        _seen(ObservedItem(item_id="b", name="Eggs", seen=True)),
        "scan_3",
        location=StorageLocation.FRIDGE,
        today=TODAY,
        now=NOW + timedelta(hours=13),
    )
    missed = next(item for item in second.items if item.label == "dairy_milk_01")
    assert missed.status is ItemStatus.CONSUMED
    assert missed.resolved_by is ResolvedBy.SCAN
    assert missed.resolved_at == TODAY
    assert missed.missed_scans == 2


@pytest.mark.parametrize(
    ("location", "kind", "hours"),
    [
        (StorageLocation.FREEZER, StorageKind.FREEZER, 13),
        (StorageLocation.PANTRY, StorageKind.PANTRY, 13),
    ],
)
def test_freezer_and_pantry_require_three_misses(
    location: StorageLocation,
    kind: StorageKind,
    hours: int,
) -> None:
    item = _item(name="Frozen peas", location=location)
    other = _item("b", name="Ice cream", location=location)
    items = [item, other]
    for index, offset in enumerate((0, hours, hours * 2)):
        diff = process_scan(
            items,
            _seen(ObservedItem(item_id="b", name="Ice cream", seen=True)),
            f"scan_{index}",
            location=location,
            location_kind=kind,
            today=TODAY,
            now=NOW + timedelta(hours=offset),
        )
        items = diff.items
        current = next(row for row in items if row.label == "dairy_milk_01")
        if index < 2:
            assert current.status is ItemStatus.UNSEEN
            assert current.resolved_by is None
        else:
            assert current.status is ItemStatus.CONSUMED
            assert current.resolved_by is ResolvedBy.SCAN
            assert current.missed_scans == 3


def test_expired_missing_item_asks_used_or_tossed_instead_of_auto_consuming() -> None:
    milk = _item(expires_at=TODAY - timedelta(days=1), expiry_source=ExpirySource.ESTIMATE)
    other = _item("b", name="Eggs")
    items = [milk, other]
    for index, offset in enumerate((0, 13)):
        diff = process_scan(
            items,
            _seen(ObservedItem(item_id="b", name="Eggs", seen=True)),
            f"scan_{index}",
            location=StorageLocation.FRIDGE,
            today=TODAY,
            now=NOW + timedelta(hours=offset),
        )
        items = diff.items
    current = next(row for row in items if row.label == "dairy_milk_01")
    assert current.status is ItemStatus.UNSEEN
    assert current.pending_question == "used_or_tossed"
    assert current.resolved_by is None

    seen = process_scan(
        items,
        _seen(
            ObservedItem(item_id="b", name="Eggs", seen=True),
            ObservedItem(item_id="dairy_milk_01", name="Milk", seen=True),
        ),
        "scan_seen",
        location=StorageLocation.FRIDGE,
        today=TODAY,
        now=NOW + timedelta(hours=14),
    )
    current = next(row for row in seen.items if row.label == "dairy_milk_01")
    assert current.pending_question is None
    assert current.status is ItemStatus.PRESENT


def test_restock_detection_resets_purchase_date_and_clears_shopping_name() -> None:
    old_label = _item(
        "dairy_milk_01",
        name="Milk",
        expires_at=date(2027, 1, 15),
        expiry_source=ExpirySource.LABEL,
    )
    new_label_diff = process_scan(
        [old_label],
        _seen(
            ObservedItem(
                item_id="dairy_milk_01",
                name="Milk",
                seen=True,
                observed_expires_at=date(2027, 1, 20),
            )
        ),
        "scan_restock",
        location=StorageLocation.FRIDGE,
        today=TODAY,
        now=NOW,
    )
    restocked = new_label_diff.items[0]
    assert restocked.expires_at == date(2027, 1, 20)
    assert restocked.expiry_source is ExpirySource.LABEL
    assert restocked.bought_at == TODAY
    assert new_label_diff.shopping_clear_names == ["Milk"]

    low = _item(
        "dairy_milk_01",
        name="Milk",
        amount_left=ItemAmountLeft.LOW,
        expiry_source=ExpirySource.LABEL,
        expires_at=date(2027, 1, 15),
    )
    full_diff = process_scan(
        [low],
        _seen(
            ObservedItem(
                item_id="dairy_milk_01",
                name="Milk",
                seen=True,
                amount_left=ItemAmountLeft.FULL,
            )
        ),
        "scan_full",
        location=StorageLocation.FRIDGE,
        today=TODAY,
        now=NOW,
    )
    full = full_diff.items[0]
    assert full.amount_left is ItemAmountLeft.FULL
    assert full.bought_at == TODAY
    assert full.expiry_source is ExpirySource.ESTIMATE
    assert full.expires_at == TODAY + timedelta(days=7)
    assert "Milk" in full_diff.shopping_clear_names


def test_moves_adjust_clock_for_freezer_and_fridge() -> None:
    fridge = _item("veg_spinach_01", name="Spinach", location=StorageLocation.FRIDGE)
    to_freezer = process_scan(
        [fridge],
        _seen(ObservedItem(item_id="veg_spinach_01", name="Spinach", seen=True)),
        "scan_freeze",
        location=StorageLocation.FREEZER,
        location_kind=StorageKind.FREEZER,
        location_kinds=KINDS,
        today=TODAY,
        now=NOW,
    ).items[0]
    assert to_freezer.storage_location == StorageLocation.FREEZER
    assert to_freezer.bought_at == TODAY
    assert to_freezer.expires_at == TODAY + timedelta(days=180)
    assert to_freezer.expiry_source is ExpirySource.ESTIMATE

    from_freezer = process_scan(
        [to_freezer],
        _seen(ObservedItem(item_id="veg_spinach_01", name="Spinach", seen=True)),
        "scan_thaw",
        location=StorageLocation.FRIDGE,
        location_kind=StorageKind.FRIDGE,
        location_kinds=KINDS,
        today=TODAY,
        now=NOW + timedelta(hours=1),
    ).items[0]
    assert from_freezer.storage_location == StorageLocation.FRIDGE
    assert from_freezer.expires_at == TODAY + timedelta(days=3)
    assert from_freezer.expiry_source is ExpirySource.ESTIMATE


def test_shopping_list_auto_add_undo_clear_and_cooldown(
    admin_conn,
    make_household,
) -> None:
    household = make_household(house_name="Shopping household")
    household_id = household["household_id"]
    milk = _item(
        "dairy_milk_01",
        name="Milk",
        status=ItemStatus.CONSUMED,
        expires_at=TODAY,
        expiry_source=ExpirySource.ESTIMATE,
    )
    # Set up an active milk item and auto-consume it via the shared scan apply path.
    active = milk.model_copy(update={"status": ItemStatus.PRESENT})
    other = _item("b", name="Eggs")
    with admin_conn.transaction():
        db.upsert_item(admin_conn, household_id, active)
        db.upsert_item(admin_conn, household_id, other)
    scan = ScanRecord(
        scan_id=str(uuid4()),
        video_path="clip.mp4",
        tier=service.ScanTier.ROUTINE,
        location=StorageLocation.FRIDGE,
        status=service.ScanStatus.PROCESSING,
        created_at=NOW,
    )
    with admin_conn.transaction():
        db.insert_scan(admin_conn, household_id, scan)
    result = ScanResult(
        scan_id=scan.scan_id,
        observations=[ObservedItem(item_id="b", name="Eggs", seen=True)],
    )
    # Apply two 13h-apart misses for the fridge item.
    from escence import db as db_module

    for offset in (0, 13):
        with db_module.household_transaction(admin_conn, household_id):
            service.apply_scan_to_inventory(
                admin_conn,
                household_id=household_id,
                scan=scan,
                result=result,
                location_kind=StorageKind.FRIDGE,
                location_kinds=KINDS,
                today=TODAY,
                now=NOW + timedelta(hours=offset),
            )
    with db_module.household_transaction(admin_conn, household_id):
        shopping = db.list_shopping_items(admin_conn, household_id)
    assert [entry.name for entry in shopping] == ["Milk"]
    assert shopping[0].last_outcome == "used"
    assert shopping[0].source_item_id == active.id

    # Undoing the auto-consumed item restores it and removes the auto entry.
    restored = service.confirm_item(active.id, household_id=household_id)
    assert restored.status is ItemStatus.PRESENT
    assert restored.resolved_by is None
    with db_module.household_transaction(admin_conn, household_id):
        assert db.list_shopping_items(admin_conn, household_id) == []

    # Dismissing a manual entry suppresses automatic re-suggestion for 14 days.
    with db_module.household_transaction(admin_conn, household_id):
        entry = db.insert_shopping_item(
            admin_conn,
            household_id,
            name="Bread",
            normalized_name="bread",
        )
        assert entry is not None
        db.update_shopping_status(admin_conn, household_id, entry.id, ShoppingStatus.DISMISSED)
        suppressed = service._suggest_shopping(admin_conn, household_id, "Bread")
        assert suppressed is None

    # Manual add still allows the user to add it explicitly.
    manual = service.add_shopping_item("Bread", household_id=household_id)
    assert manual.name == "Bread"

    with db_module.household_transaction(admin_conn, household_id):
        stored_scan = db.get_scan(admin_conn, household_id, scan.scan_id)
        assert stored_scan is not None
        db.update_scan(
            admin_conn,
            household_id,
            stored_scan.model_copy(update={"status": service.ScanStatus.COMPLETED}),
        )

    # A new/restocked scan clears the open entry automatically.
    scan_bread = ScanRecord(
        scan_id=str(uuid4()),
        video_path="clip2.mp4",
        tier=service.ScanTier.ROUTINE,
        location=StorageLocation.FRIDGE,
        status=service.ScanStatus.PROCESSING,
        created_at=NOW,
    )
    with admin_conn.transaction():
        db.insert_scan(admin_conn, household_id, scan_bread)
    with db_module.household_transaction(admin_conn, household_id):
        service.apply_scan_to_inventory(
            admin_conn,
            household_id=household_id,
            scan=scan_bread,
            result=ScanResult(
                scan_id=scan_bread.scan_id,
                observations=[ObservedItem(item_id=None, name="Bread", seen=True)],
            ),
            location_kind=StorageKind.FRIDGE,
            location_kinds=KINDS,
            today=TODAY,
            now=NOW + timedelta(days=1),
        )
        assert [entry.name for entry in db.list_shopping_items(admin_conn, household_id)] == []


def test_resolve_adds_shopping_entry_and_skips_leftovers_or_unidentified(
    admin_conn,
    auth_client,
) -> None:
    household_id = "00000000-0000-0000-0000-000000000002"
    milk = _item("dairy_milk_01", name="Milk")
    leftovers = _item("meal_leftover_01", name="Leftovers")
    unknown = _item("item_unknown_01", name="Unclear thing", identified=False)
    with admin_conn.transaction():
        for item in (milk, leftovers, unknown):
            db.upsert_item(admin_conn, household_id, item)

    assert (
        auth_client.post(f"/inventory/{milk.id}/resolve", json={"status": "WASTED"}).status_code
        == 200
    )
    assert (
        auth_client.post(
            f"/inventory/{leftovers.id}/resolve", json={"status": "CONSUMED"}
        ).status_code
        == 200
    )
    assert (
        auth_client.post(
            f"/inventory/{unknown.id}/resolve", json={"status": "CONSUMED"}
        ).status_code
        == 200
    )

    shopping = auth_client.get("/shopping-list")
    assert shopping.status_code == 200
    entries = shopping.json()
    assert [entry["name"] for entry in entries] == ["Milk"]
    assert entries[0]["last_outcome"] == "wasted"


def test_shopping_list_api_and_household_isolation(
    auth_client,
    admin_conn,
    make_household,
    make_client,
) -> None:
    created = auth_client.post("/shopping-list", json={"name": "Oat milk"})
    assert created.status_code == 201
    assert created.json()["name"] == "Oat milk"
    duplicate = auth_client.post("/shopping-list", json={"name": "oat milk"})
    assert duplicate.status_code == 201
    listed = auth_client.get("/shopping-list")
    assert [entry["name"] for entry in listed.json()] == ["Oat milk"]

    entry_id = listed.json()[0]["id"]
    dismissed = auth_client.patch(
        f"/shopping-list/{entry_id}",
        json={"status": "dismissed"},
    )
    assert dismissed.status_code == 200
    assert dismissed.json()["status"] == "dismissed"
    assert auth_client.get("/shopping-list").json() == []
    assert (
        auth_client.patch(
            f"/shopping-list/{uuid4()}",
            json={"status": "purchased"},
        ).status_code
        == 404
    )

    other = make_household(house_name="Other shopping household")
    other_client = make_client(other["user_id"])
    assert other_client.get("/shopping-list").json() == []
    created_other = other_client.post("/shopping-list", json={"name": "Eggs"})
    assert created_other.status_code == 201
    assert all(entry["name"] != "Eggs" for entry in auth_client.get("/shopping-list").json())
