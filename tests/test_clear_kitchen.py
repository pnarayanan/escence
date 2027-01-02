"""Tests for clearing kitchen data while keeping the household."""

from datetime import date, timedelta
from uuid import uuid4

from escence import db
from escence.context import LOCAL_HOUSEHOLD_ID
from escence.schemas import (
    InventoryItem,
    ItemStatus,
    ScanRecord,
    ScanStatus,
    ScanTier,
    StorageLocation,
)


def _item(name: str) -> InventoryItem:
    return InventoryItem(
        id=str(uuid4()),
        label=f"{name}_01",
        name=name,
        storage_location=StorageLocation.FRIDGE,
        status=ItemStatus.PRESENT,
        expiry_source="estimate",
        expires_at=date.today() + timedelta(days=2),
    )


def test_clear_kitchen_removes_inventory_scans_shopping_but_keeps_household(
    admin_conn,
    auth_client,
    tmp_path,
) -> None:
    db.upsert_item(admin_conn, LOCAL_HOUSEHOLD_ID, _item("spinach"))

    video = tmp_path / "scan.mp4"
    video.write_bytes(b"video")
    raw = tmp_path / "raw.json"
    raw.write_text("{}")
    scan_id = str(uuid4())
    db.insert_scan(
        admin_conn,
        LOCAL_HOUSEHOLD_ID,
        ScanRecord(
            scan_id=scan_id,
            video_path=str(video),
            raw_response_path=str(raw),
            tier=ScanTier.ROUTINE,
            location=StorageLocation.FRIDGE,
            status=ScanStatus.COMPLETED,
        ),
    )

    assert auth_client.post("/shopping-list", json={"name": "Milk"}).status_code == 201
    assert (
        auth_client.post(
            "/locations",
            json={"name": "Garage shelf", "kind": "pantry"},
        ).status_code
        == 201
    )
    assert (
        auth_client.put(
            "/meal-preferences",
            json={
                "diet": "vegetarian",
                "cuisines": ["indian"],
                "meal_types": ["dinner"],
                "avoid_ingredients": ["peanuts"],
                "max_prep_minutes": 30,
            },
        ).status_code
        == 200
    )

    response = auth_client.delete(f"/households/{LOCAL_HOUSEHOLD_ID}/data")
    assert response.status_code == 204

    assert auth_client.get("/inventory").json() == []
    assert auth_client.get("/scans").json() == []
    assert auth_client.get("/shopping-list").json() == []
    assert not video.exists()
    assert not raw.exists()

    # Household, locations, and meal preferences survive a fresh start.
    assert auth_client.get("/auth/me").status_code == 200
    location_names = {entry["name"] for entry in auth_client.get("/locations").json()}
    assert "garage_shelf" in location_names
    prefs = auth_client.get("/meal-preferences").json()
    assert prefs["diet"] == "vegetarian"
    assert prefs["cuisines"] == ["indian"]


def test_clear_kitchen_rejects_active_scans(admin_conn, auth_client) -> None:
    db.upsert_item(admin_conn, LOCAL_HOUSEHOLD_ID, _item("spinach"))
    db.insert_scan(
        admin_conn,
        LOCAL_HOUSEHOLD_ID,
        ScanRecord(
            scan_id=str(uuid4()),
            video_path="scan-video-key",
            tier=ScanTier.ROUTINE,
            location=StorageLocation.FRIDGE,
            status=ScanStatus.PROCESSING,
        ),
    )
    response = auth_client.delete(f"/households/{LOCAL_HOUSEHOLD_ID}/data")
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "scan_in_progress"
    assert len(auth_client.get("/inventory").json()) == 1


def test_clear_kitchen_requires_owner_and_matching_household(
    admin_conn,
    make_household,
    make_bearer_client,
) -> None:
    house = make_household(house_name="Clear house")
    other = make_household(house_name="Other clear house")
    member_id = str(uuid4())
    with admin_conn.transaction():
        admin_conn.execute(
            "INSERT INTO users (id, email, name) VALUES (%s, %s, %s)",
            (member_id, f"{member_id}@example.com", "Member"),
        )
        admin_conn.execute(
            """
            INSERT INTO memberships (household_id, user_id, role)
            VALUES (%s, %s, 'member')
            """,
            (house["household_id"], member_id),
        )

    owner_client = make_bearer_client(house["user_id"])
    member_client = make_bearer_client(member_id)
    other_client = make_bearer_client(other["user_id"])

    forbidden = member_client.delete(f"/households/{house['household_id']}/data")
    assert forbidden.status_code == 403
    assert forbidden.json()["detail"]["code"] == "forbidden"

    missing = other_client.delete(f"/households/{house['household_id']}/data")
    assert missing.status_code == 404

    assert owner_client.delete(f"/households/{house['household_id']}/data").status_code == 204
