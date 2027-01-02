"""Offline tests for deterministic recipe matching and meal preferences."""

from datetime import date, timedelta

from escence import recipes
from escence.schemas import (
    InventoryItem,
    ItemStatus,
    MealDiet,
    MealPreferences,
    MealType,
)

TODAY = date(2027, 1, 1)


def _item(
    name: str,
    *,
    days: int | None = None,
    status: ItemStatus = ItemStatus.PRESENT,
    identified: bool = True,
    pending_question: str | None = None,
) -> InventoryItem:
    return InventoryItem(
        id=f"id-{name}-{days}-{status.value}",
        label=f"{name}_01",
        name=name,
        status=status,
        identified=identified,
        pending_question=pending_question,
        expires_at=(TODAY + timedelta(days=days)) if days is not None else None,
    )


def _kitchen() -> list[InventoryItem]:
    return [
        _item("spinach", days=0),
        _item("chickpeas"),
        _item("cucumber"),
        _item("tomato"),
        _item("lemon"),
        _item("yogurt", days=2),
        _item("berries", days=3),
        _item("oats"),
        _item("honey"),
    ]


def test_catalog_has_unique_ids_and_complete_recipes() -> None:
    ids = [recipe.recipe_id for recipe in recipes.RECIPES]
    assert len(ids) == len(set(ids))
    assert len(recipes.RECIPES) >= 15
    for recipe in recipes.RECIPES:
        assert recipe.ingredients
        assert recipe.steps
        assert recipe.meal_types
        assert recipe.cuisines
        assert recipe.diet_tags


def test_suggestions_use_available_items_and_prioritize_expiring_food() -> None:
    ideas = recipes.suggest_meal_ideas(
        _kitchen(),
        MealPreferences(),
        today=TODAY,
        limit=3,
    )
    assert ideas
    top = ideas[0]
    assert top.recipe_id == "chickpea-spinach-bowl"
    assert top.missing_ingredients == []
    spinach = next(use for use in top.uses if use.ingredient == "Spinach")
    assert spinach.item_name == "spinach"
    assert spinach.days_until_expiry == 0
    assert all(idea.recipe_id in {recipe.recipe_id for recipe in recipes.RECIPES} for idea in ideas)


def test_preferences_filter_diet_cuisine_meal_and_prep_time() -> None:
    kitchen = [
        _item("oats"),
        _item("onion"),
        _item("tomato"),
        _item("carrot"),
        _item("peas"),
        _item("cilantro"),
        _item("eggs"),
    ]
    vegan = MealPreferences(
        diet=MealDiet.VEGAN,
        cuisines=["indian"],
        meal_types=[MealType.BREAKFAST],
        max_prep_minutes=20,
    )
    ideas = recipes.suggest_meal_ideas(
        kitchen,
        vegan,
        today=TODAY,
        limit=6,
    )
    assert [idea.recipe_id for idea in ideas] == ["masala-oats"]
    assert all("vegan" in idea.diet_tags for idea in ideas)
    assert all(idea.prep_minutes <= 20 for idea in ideas)
    assert all("indian" in idea.cuisines for idea in ideas)

    high_protein = MealPreferences(diet=MealDiet.HIGH_PROTEIN)
    ideas = recipes.suggest_meal_ideas(
        kitchen,
        high_protein,
        today=TODAY,
        limit=6,
    )
    assert ideas
    assert all("high_protein" in idea.diet_tags for idea in ideas)

    dinner_only = recipes.suggest_meal_ideas(
        kitchen,
        MealPreferences(),
        today=TODAY,
        limit=6,
        meal=MealType.DINNER,
    )
    assert all(MealType.DINNER in idea.meal_types for idea in dinner_only)


def test_avoid_ingredients_are_hard_filters_with_common_groups() -> None:
    kitchen = _kitchen()
    dairy_free = recipes.suggest_meal_ideas(
        kitchen,
        MealPreferences(avoid_ingredients=["dairy"]),
        today=TODAY,
        limit=6,
    )
    assert dairy_free
    assert not any(
        use.ingredient.lower() in {"yogurt", "cheese", "feta", "milk", "paneer"}
        for idea in dairy_free
        for use in idea.uses
    )
    assert all(
        "greek-yogurt-berry-oats" != idea.recipe_id and "fruit-yogurt-bowl" != idea.recipe_id
        for idea in dairy_free
    )

    no_spinach = recipes.suggest_meal_ideas(
        kitchen,
        MealPreferences(avoid_ingredients=["spinach"]),
        today=TODAY,
        limit=10,
    )
    assert all(idea.recipe_id != "chickpea-spinach-bowl" for idea in no_spinach)


def test_past_pending_unidentified_and_resolved_items_are_not_used() -> None:
    kitchen = [
        _item("spinach", days=-1),
        _item("chickpeas"),
        _item("cucumber", pending_question="used_or_tossed"),
        _item("tomato", identified=False),
        _item("lemon", status=ItemStatus.CONSUMED),
    ]
    ideas = recipes.suggest_meal_ideas(
        kitchen,
        MealPreferences(),
        today=TODAY,
        limit=3,
    )
    # Only chickpeas remain usable, so no multi-ingredient recipe qualifies.
    assert ideas == []
    assert recipes.missing_ingredients_for_recipe(
        recipes.recipe_by_id("chickpea-spinach-bowl"),
        kitchen,
        today=TODAY,
    ) == ["Spinach", "Cucumber", "Tomato", "Lemon"]


def test_missing_ingredients_for_a_known_recipe() -> None:
    recipe = recipes.recipe_by_id("chickpea-spinach-bowl")
    assert recipe is not None
    missing = recipes.missing_ingredients_for_recipe(
        recipe,
        [_item("spinach"), _item("chickpeas")],
        today=TODAY,
    )
    assert missing == ["Cucumber", "Tomato", "Lemon"]
    assert recipes.recipe_by_id("not-a-recipe") is None


def test_empty_kitchen_returns_no_ideas() -> None:
    assert recipes.suggest_meal_ideas([], MealPreferences(), today=TODAY) == []
