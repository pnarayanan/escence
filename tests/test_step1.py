"""Tests for Step 1: trustworthy dates, storage kinds, names, and timezone."""

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest

from escence import db, service
from escence.adapters.base import build_scan_prompt
from escence.diff_engine import process_scan
from escence.presets import estimate_expiry, lookup_preset
from escence.schemas import (
    ExpirySource,
    InventoryItem,
    ItemAmountLeft,
    ItemStatus,
    ObservedItem,
    ScanRequest,
    ScanResult,
    ScanTier,
    StorageKind,
    StorageLocation,
)


@pytest.mark.parametrize(
    ("text", "expected_name"),
    [
        ("vegetable egg rolls", "Egg roll"),
        ("eggplant", "Eggplant"),
        ("pineapple", "Pineapple"),
        ("grapefruit", "Grapefruit"),
        ("spearmint tea", "Tea"),
        ("tomato paste", "Tomato paste"),
        ("strawberries", "Strawberry"),
        ("blueberries", "Blueberry"),
        ("strawberries, blueberries", "Strawberry"),
        ("bag of spinach", "Spinach"),
        ("red (purple) cabbage", "Cabbage"),
        ("2 slices of bread with butter", "Bread"),
        ("Organic Whole Milk", "Milk"),
        ("Whole Milk Yogurt", "Yogurt"),
    ],
)
def test_preset_matching_uses_whole_words_and_longest_match(
    text: str,
    expected_name: str,
) -> None:
    preset = lookup_preset(text)
    assert preset is not None
    assert preset.name == expected_name


@pytest.mark.parametrize(
    "text",
    ["okra", "cheese", "mozzarella", "bread", "meat", "leftovers", "frozen food"],
)
def test_extended_catalog_has_entries(text: str) -> None:
    assert lookup_preset(text) is not None


def test_unmatched_food_returns_none() -> None:
    assert lookup_preset("Dragonfruit") is None
    assert lookup_preset("round tub with peach lid marked 'M'") is None
    assert lookup_preset("yellow baking bag (partially hidden)") is None


def test_label_expiry_is_not_overwritten_by_later_estimate(monkeypatch) -> None:
    milk = InventoryItem(
        id=str(uuid4()),
        label="dairy_milk_01",
        name="Milk",
        storage_location=StorageLocation.FRIDGE,
        status=ItemStatus.PRESENT,
        bought_at=date(2026, 12, 25),
        expires_at=date(2027, 1, 20),
        expiry_source=ExpirySource.LABEL,
    )
    today = date(2026, 12, 30)

    seen_without_label = process_scan(
        [milk],
        ScanResult(
            scan_id="scan_1",
            observations=[
                ObservedItem(item_id="dairy_milk_01", name="Milk", seen=True)
            ],
        ),
        "scan_1",
        location=StorageLocation.FRIDGE,
        location_kind=StorageKind.FRIDGE,
        today=today,
    )
    after = seen_without_label.items[0]
    assert after.expires_at == date(2027, 1, 20)
    assert after.expiry_source is ExpirySource.LABEL

    newer_label = process_scan(
        [after],
        ScanResult(
            scan_id="scan_2",
            observations=[
                ObservedItem(
                    item_id="dairy_milk_01",
                    name="Milk",
                    seen=True,
                    observed_expires_at=date(2027, 1, 25),
                )
            ],
        ),
        "scan_2",
        location=StorageLocation.FRIDGE,
        location_kind=StorageKind.FRIDGE,
        today=today,
    ).items[0]
    assert newer_label.expires_at == date(2027, 1, 25)
    assert newer_label.expiry_source is ExpirySource.LABEL


def test_estimates_and_labels_are_tagged_by_source() -> None:
    bought = date(2026, 12, 25)
    estimate = process_scan(
        [],
        ScanResult(
            scan_id="scan_est",
            observations=[ObservedItem(name="Milk", category="Dairy & eggs", seen=True)],
        ),
        "scan_est",
        location=StorageLocation.FRIDGE,
        location_kind=StorageKind.FRIDGE,
        today=bought,
    ).items[0]
    assert estimate.expiry_source is ExpirySource.ESTIMATE
    assert estimate.expires_at == bought + timedelta(days=7)

    label = process_scan(
        [],
        ScanResult(
            scan_id="scan_label",
            observations=[
                ObservedItem(
                    name="Milk",
                    category="Dairy & eggs",
                    seen=True,
                    observed_expires_at=date(2027, 1, 20),
                )
            ],
        ),
        "scan_label",
        location=StorageLocation.FRIDGE,
        location_kind=StorageKind.FRIDGE,
        today=bought,
    ).items[0]
    assert label.expiry_source is ExpirySource.LABEL
    assert label.expires_at == date(2027, 1, 20)


def test_storage_kind_changes_shelf_life_and_category_differences() -> None:
    bought = date(2026, 12, 25)
    fridge, _ = estimate_expiry(
        "Spinach", bought, location_kind=StorageKind.FRIDGE
    )
    freezer, _ = estimate_expiry(
        "Spinach", bought, location_kind=StorageKind.FREEZER
    )
    assert fridge == bought + timedelta(days=5)
    assert freezer is not None and fridge is not None
    assert freezer > fridge

    pantry_bread, _ = estimate_expiry(
        "Bread", bought, location_kind=StorageKind.PANTRY
    )
    counter_bread, _ = estimate_expiry(
        "Bread", bought, location_kind=StorageKind.COUNTER
    )
    assert pantry_bread == bought + timedelta(days=5)
    assert counter_bread == bought + timedelta(days=3)


def test_custom_freezer_location_gets_freezer_shelf_life() -> None:
    location = StorageLocation("garage_freezer")
    diff = process_scan(
        [],
        ScanResult(
            scan_id="scan_freezer",
            observations=[ObservedItem(name="Spinach", seen=True)],
        ),
        "scan_freezer",
        location=location,
        location_kind=StorageKind.FREEZER,
        today=date(2026, 12, 25),
    )
    item = diff.items[0]
    assert item.storage_location == location
    assert item.expiry_source is ExpirySource.ESTIMATE
    assert item.expires_at == date(2026, 12, 25) + timedelta(days=180)


def test_scan_prompt_describes_plain_names_and_new_fields() -> None:
    request = ScanRequest(
        scan_id="scan_prompt",
        video_path="clip.mp4",
        location=StorageLocation.FRIDGE,
        tier=ScanTier.ROUTINE,
        inventory_items=[
            InventoryItem(
                id=str(uuid4()),
                label="dairy_milk_01",
                name="Milk",
                identified=True,
                brand="Acme",
                amount_left=ItemAmountLeft.SOME,
            )
        ],
    )
    prompt = build_scan_prompt(request, include_json_schema=True)
    assert "plain grocery name" in prompt
    assert "`brand`" in prompt
    assert "`identified`" in prompt
    assert "`amount_left`" in prompt
    assert '"brand": "Acme"' in prompt
    assert '"amount_left": "some"' in prompt


def test_unexpected_new_field_values_do_not_fail_observation() -> None:
    observation = ObservedItem(
        name="Milk",
        brand=["unexpected"],
        identified="unclear",
        amount_left="almost empty",
    )
    assert observation.brand is None
    assert observation.identified is False
    assert observation.amount_left is ItemAmountLeft.UNKNOWN

    low = ObservedItem(name="Milk", identified="yes", amount_left="LOW")
    assert low.identified is True
    assert low.amount_left is ItemAmountLeft.LOW


def test_local_day_start_utc_uses_household_timezone() -> None:
    instant = datetime(2026, 12, 31, 1, 0, tzinfo=UTC)
    start = service.local_day_start_utc(instant, "America/Los_Angeles")
    assert start == datetime(2026, 12, 30, 8, 0, tzinfo=UTC)
    kiritimati = service.local_day_start_utc(instant, "Pacific/Kiritimati")
    assert kiritimati == datetime(2026, 12, 30, 10, 0, tzinfo=UTC)


def test_timezone_api_and_owner_permissions(
    admin_conn,
    make_household,
    make_client,
) -> None:
    household = make_household(house_name="Timezone household")
    owner = make_client(household["user_id"])
    member_id = str(uuid4())
    admin_conn.execute(
        "INSERT INTO users (id, email, name) VALUES (%s, %s, %s)",
        (member_id, "tz-member@example.com", "Member"),
    )
    admin_conn.execute(
        "INSERT INTO memberships (household_id, user_id, role) VALUES (%s, %s, 'member')",
        (household["household_id"], member_id),
    )
    member = make_client(member_id)
    url = f"/households/{household['household_id']}/timezone"

    assert owner.get("/auth/me").json()["timezone"] == "UTC"
    invalid = owner.patch(url, json={"timezone": "Not/A_Zone"})
    assert invalid.status_code == 422
    assert invalid.json()["detail"]["code"] == "invalid_timezone"

    denied = member.patch(url, json={"timezone": "America/Los_Angeles"})
    assert denied.status_code == 403

    updated = owner.patch(url, json={"timezone": "America/Los_Angeles"})
    assert updated.status_code == 200
    assert updated.json() == {"timezone": "America/Los_Angeles"}
    assert owner.get("/auth/me").json()["timezone"] == "America/Los_Angeles"

    auto = member.patch(url, json={"timezone": "Europe/London", "auto": True})
    assert auto.status_code == 200
    assert auto.json() == {"timezone": "America/Los_Angeles"}


def test_digest_uses_household_timezone_and_skips_unidentified(
    admin_conn,
    make_household,
) -> None:
    household = make_household(house_name="Digest timezone household")
    household_id = household["household_id"]
    admin_conn.execute(
        "UPDATE households SET timezone = %s WHERE id = %s",
        ("Pacific/Kiritimati", household_id),
    )
    today = service.today_in_timezone("Pacific/Kiritimati")
    identified = InventoryItem(
        id=str(uuid4()),
        label="dairy_milk_01",
        name="Milk",
        storage_location=StorageLocation.FRIDGE,
        status=ItemStatus.UNSEEN,
        bought_at=today,
        expires_at=today,
        identified=True,
    )
    unidentified = InventoryItem(
        id=str(uuid4()),
        label="item_unknown_01",
        name="Unclear",
        storage_location=StorageLocation.FRIDGE,
        status=ItemStatus.UNSEEN,
        bought_at=today,
        expires_at=today,
        identified=False,
    )
    for item in (identified, unidentified):
        db.upsert_item(admin_conn, household_id, item)

    digest = service.build_digest(household_id=household_id)
    assert digest.as_of == today
    assert [item.id for item in digest.unseen] == [identified.id]
    assert [item.id for item in digest.expiring_soon] == [identified.id]
