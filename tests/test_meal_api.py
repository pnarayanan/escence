"""HTTP tests for meal preferences, ideas, and recipe-gap shopping items."""

from datetime import date, timedelta
from uuid import uuid4

from escence import db
from escence.context import LOCAL_HOUSEHOLD_ID
from escence.schemas import InventoryItem, ItemStatus, StorageLocation


def _item(name: str, **overrides) -> InventoryItem:
    return InventoryItem(
        id=str(uuid4()),
        label=f"{name}_01",
        name=name,
        storage_location=StorageLocation.FRIDGE,
        status=ItemStatus.PRESENT,
        expiry_source="estimate",
        expires_at=date.today() + timedelta(days=1),
        **overrides,
    )


def test_meal_preferences_and_recipe_ideas_api(admin_conn, auth_client) -> None:
    for name, overrides in (
        ("oats", {}),
        ("onion", {}),
        ("tomato", {}),
        ("eggs", {}),
        ("cilantro", {}),
    ):
        db.upsert_item(admin_conn, LOCAL_HOUSEHOLD_ID, _item(name, **overrides))

    defaults = auth_client.get("/meal-preferences")
    assert defaults.status_code == 200
    assert defaults.json()["diet"] == "any"
    assert defaults.json()["meal_types"] == ["breakfast", "lunch", "dinner"]
    assert defaults.json()["max_prep_minutes"] == 45

    saved = auth_client.put(
        "/meal-preferences",
        json={
            "diet": "vegetarian",
            "cuisines": ["Indian"],
            "meal_types": ["breakfast", "lunch"],
            "avoid_ingredients": ["Peanuts", "peanuts"],
            "max_prep_minutes": 20,
        },
    )
    assert saved.status_code == 200
    assert saved.json()["diet"] == "vegetarian"
    assert saved.json()["cuisines"] == ["indian"]
    assert saved.json()["avoid_ingredients"] == ["peanuts"]

    ideas = auth_client.get("/meal-ideas?meal=breakfast&limit=3")
    assert ideas.status_code == 200
    body = ideas.json()
    assert {idea["recipe_id"] for idea in body} >= {"masala-scrambled-eggs", "masala-oats"}
    assert all("indian" in idea["cuisines"] for idea in body)
    assert all(idea["prep_minutes"] <= 20 for idea in body)
    assert all("breakfast" in idea["meal_types"] for idea in body)

    add_missing = auth_client.post("/meal-ideas/masala-oats/add-missing")
    assert add_missing.status_code == 200
    added_names = {entry["name"] for entry in add_missing.json()}
    assert added_names == {"Carrot", "Peas"}

    again = auth_client.post("/meal-ideas/masala-oats/add-missing")
    assert again.status_code == 200
    assert {entry["name"] for entry in again.json()} == {"Carrot", "Peas"}
    shopping = auth_client.get("/shopping-list").json()
    assert {entry["name"] for entry in shopping} == {"Carrot", "Peas"}

    assert auth_client.post("/meal-ideas/not-a-recipe/add-missing").status_code == 404
    assert auth_client.get("/meal-ideas?limit=0").status_code == 422
    assert auth_client.get("/meal-ideas?meal=snack").status_code == 422


def test_meal_preferences_are_household_isolated(make_household, make_bearer_client) -> None:
    house_a = make_household(house_name="Meal House A")
    house_b = make_household(house_name="Meal House B")
    client_a = make_bearer_client(house_a["user_id"])
    client_b = make_bearer_client(house_b["user_id"])

    response = client_a.put(
        "/meal-preferences",
        json={
            "diet": "vegan",
            "cuisines": ["indian"],
            "meal_types": ["dinner"],
            "avoid_ingredients": ["dairy"],
            "max_prep_minutes": 30,
        },
    )
    assert response.status_code == 200

    prefs_b = client_b.get("/meal-preferences").json()
    assert prefs_b["diet"] == "any"
    assert prefs_b["cuisines"] == []
    assert prefs_b["meal_types"] == ["breakfast", "lunch", "dinner"]

    assert client_b.get("/meal-ideas").json() == []
    assert client_b.post("/meal-ideas/masala-oats/add-missing").status_code == 200
    assert client_a.get("/shopping-list").json() == []
    assert client_b.get("/shopping-list").json() != []
