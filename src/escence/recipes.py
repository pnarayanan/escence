"""Curated, deterministic recipe ideas grounded in current kitchen inventory."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from escence.schemas import (
    InventoryItem,
    ItemStatus,
    MealDiet,
    MealIdea,
    MealIdeaUse,
    MealPreferences,
    MealType,
)


@dataclass(frozen=True, slots=True)
class RecipeIngredient:
    name: str
    aliases: tuple[str, ...] = ()

    @property
    def display(self) -> str:
        return self.name[:1].upper() + self.name[1:]

    @property
    def match_terms(self) -> tuple[str, ...]:
        return (self.name, *self.aliases)


@dataclass(frozen=True, slots=True)
class Recipe:
    recipe_id: str
    title: str
    description: str
    meal_types: tuple[MealType, ...]
    cuisines: tuple[str, ...]
    diet_tags: frozenset[str]
    prep_minutes: int
    ingredients: tuple[RecipeIngredient, ...]
    steps: tuple[str, ...]


def _ing(name: str, *aliases: str) -> RecipeIngredient:
    return RecipeIngredient(name=name, aliases=aliases)


def _recipe(
    recipe_id: str,
    title: str,
    description: str,
    *,
    meals: tuple[MealType, ...],
    cuisines: tuple[str, ...],
    diets: tuple[str, ...],
    minutes: int,
    ingredients: tuple[RecipeIngredient, ...],
    steps: tuple[str, ...],
) -> Recipe:
    return Recipe(
        recipe_id=recipe_id,
        title=title,
        description=description,
        meal_types=meals,
        cuisines=cuisines,
        diet_tags=frozenset(diets),
        prep_minutes=minutes,
        ingredients=ingredients,
        steps=steps,
    )


_B = MealType.BREAKFAST
_L = MealType.LUNCH
_D = MealType.DINNER


RECIPES: tuple[Recipe, ...] = (
    _recipe(
        "chickpea-spinach-bowl",
        "Mediterranean chickpea spinach bowl",
        "A bright chickpea bowl with spinach, cucumber, and tomato.",
        meals=(_L, _D),
        cuisines=("mediterranean",),
        diets=("vegetarian", "vegan", "mediterranean", "high_protein", "light"),
        minutes=15,
        ingredients=(
            _ing("chickpeas", "chickpea", "garbanzo beans", "garbanzo"),
            _ing("spinach", "baby spinach"),
            _ing("cucumber", "cucumbers"),
            _ing("tomato", "tomatoes", "cherry tomatoes"),
            _ing("lemon", "lemons", "lemon juice"),
        ),
        steps=(
            "Rinse the chickpeas and chop the spinach, cucumber, and tomato.",
            "Toss everything with lemon juice, a little olive oil, salt, and pepper.",
            "Top with crumbled feta if you have it.",
        ),
    ),
    _recipe(
        "greek-yogurt-berry-oats",
        "Greek yogurt berry oats",
        "Creamy oats with yogurt, berries, and a little honey.",
        meals=(_B,),
        cuisines=("mediterranean", "american"),
        diets=("vegetarian", "mediterranean", "high_protein", "light"),
        minutes=5,
        ingredients=(
            _ing("yogurt", "yoghurt", "greek yogurt", "curd"),
            _ing(
                "berries",
                "berry",
                "strawberry",
                "strawberries",
                "blueberry",
                "blueberries",
                "raspberry",
                "raspberries",
                "blackberry",
                "blackberries",
                "mixed berries",
            ),
            _ing("oats", "oatmeal", "rolled oats"),
            _ing(
                "honey",
            ),
        ),
        steps=(
            "Stir the oats into the yogurt and let them soften for a few minutes.",
            "Fold in the berries and finish with a drizzle of honey.",
        ),
    ),
    _recipe(
        "spinach-mushroom-omelette",
        "Spinach mushroom omelette",
        "A quick eggs-and-greens breakfast for using up spinach.",
        meals=(_B, _L),
        cuisines=("american", "mediterranean"),
        diets=("vegetarian", "mediterranean", "high_protein", "light"),
        minutes=10,
        ingredients=(
            _ing("eggs", "egg"),
            _ing("spinach", "baby spinach"),
            _ing("mushroom", "mushrooms"),
            _ing("cheese", "cheddar", "mozzarella", "swiss cheese"),
        ),
        steps=(
            "Sauté the mushrooms and spinach until just wilted.",
            "Pour over beaten eggs, cook until set, and fold with a little cheese.",
        ),
    ),
    _recipe(
        "masala-scrambled-eggs",
        "Masala scrambled eggs",
        "Soft scrambled eggs with onion, tomato, and cilantro.",
        meals=(_B, _L),
        cuisines=("indian",),
        diets=("vegetarian", "high_protein"),
        minutes=10,
        ingredients=(
            _ing("eggs", "egg"),
            _ing("onion", "onions", "red onion", "yellow onion"),
            _ing("tomato", "tomatoes"),
            _ing("cilantro", "coriander", "fresh coriander"),
        ),
        steps=(
            "Soften the onion and tomato in a pan with a little oil.",
            "Add beaten eggs, scramble gently, and finish with cilantro.",
        ),
    ),
    _recipe(
        "masala-oats",
        "Masala oats",
        "Savory oats with vegetables and warm spices.",
        meals=(_B, _L),
        cuisines=("indian",),
        diets=("vegetarian", "vegan", "light"),
        minutes=15,
        ingredients=(
            _ing("oats", "oatmeal", "rolled oats"),
            _ing("onion", "onions", "red onion", "yellow onion"),
            _ing("tomato", "tomatoes"),
            _ing("carrot", "carrots"),
            _ing("peas", "green peas", "pea"),
        ),
        steps=(
            "Sauté the onion, carrot, and tomato with cumin and turmeric.",
            "Add the oats and water or broth, simmer until creamy, and stir in peas.",
        ),
    ),
    _recipe(
        "paneer-bhurji",
        "Paneer bhurji",
        "Crumbled paneer with onion, tomato, and bell pepper.",
        meals=(_B, _L, _D),
        cuisines=("indian",),
        diets=("vegetarian", "high_protein"),
        minutes=15,
        ingredients=(
            _ing("paneer", "indian cottage cheese"),
            _ing("onion", "onions", "red onion", "yellow onion"),
            _ing("tomato", "tomatoes"),
            _ing("bell pepper", "capsicum", "bell peppers", "red pepper", "green pepper"),
            _ing("cilantro", "coriander", "fresh coriander"),
        ),
        steps=(
            "Sauté the onion, bell pepper, and tomato until soft.",
            "Fold in crumbled paneer, warm through, and finish with cilantro.",
        ),
    ),
    _recipe(
        "dal-tadka",
        "Dal tadka",
        "Comforting lentils with onion, tomato, and garlic.",
        meals=(_L, _D),
        cuisines=("indian",),
        diets=("vegetarian", "vegan", "high_protein", "light"),
        minutes=35,
        ingredients=(
            _ing("lentils", "lentil", "dal", "daal"),
            _ing("onion", "onions", "red onion", "yellow onion"),
            _ing("tomato", "tomatoes"),
            _ing("garlic", "garlic cloves"),
            _ing("cilantro", "coriander", "fresh coriander"),
        ),
        steps=(
            "Simmer the lentils with water until tender.",
            "Sauté onion, garlic, and tomato with cumin and turmeric, then stir into the dal.",
            "Finish with cilantro and a squeeze of lemon if you have it.",
        ),
    ),
    _recipe(
        "chana-masala",
        "Chana masala",
        "Chickpeas simmered with onion, tomato, and garlic.",
        meals=(_L, _D),
        cuisines=("indian",),
        diets=("vegetarian", "vegan", "high_protein"),
        minutes=30,
        ingredients=(
            _ing("chickpeas", "chickpea", "garbanzo beans", "garbanzo"),
            _ing("onion", "onions", "red onion", "yellow onion"),
            _ing("tomato", "tomatoes"),
            _ing("garlic", "garlic cloves"),
            _ing("cilantro", "coriander", "fresh coriander"),
        ),
        steps=(
            "Sauté onion, garlic, and tomato with cumin, coriander, and turmeric.",
            "Add the chickpeas with a splash of water and simmer for 10 minutes.",
            "Finish with cilantro and lemon if you have it.",
        ),
    ),
    _recipe(
        "vegetable-khichdi",
        "Vegetable khichdi",
        "Gentle rice and lentils with carrot, peas, and onion.",
        meals=(_L, _D),
        cuisines=("indian",),
        diets=("vegetarian", "vegan", "light"),
        minutes=30,
        ingredients=(
            _ing("rice", "basmati rice", "brown rice", "white rice"),
            _ing("lentils", "lentil", "dal", "daal"),
            _ing("carrot", "carrots"),
            _ing("peas", "green peas", "pea"),
            _ing("onion", "onions", "red onion", "yellow onion"),
        ),
        steps=(
            "Rinse the rice and lentils together.",
            "Simmer with the vegetables, water, and a pinch of turmeric until soft.",
            "Finish with a little ghee or oil and salt.",
        ),
    ),
    _recipe(
        "lemon-rice",
        "Lemon rice",
        "Bright rice with lemon, cucumber, and cilantro.",
        meals=(_L, _D),
        cuisines=("indian",),
        diets=("vegetarian", "vegan", "light"),
        minutes=20,
        ingredients=(
            _ing("rice", "basmati rice", "brown rice", "white rice"),
            _ing("lemon", "lemons", "lemon juice"),
            _ing("cucumber", "cucumbers"),
            _ing("cilantro", "coriander", "fresh coriander"),
        ),
        steps=(
            "Warm cooked rice with a little oil, mustard seeds if you have them, and turmeric.",
            "Fold in lemon juice, chopped cucumber, and cilantro.",
        ),
    ),
    _recipe(
        "mediterranean-lentil-soup",
        "Mediterranean lentil soup",
        "A simple lentil soup with onion, carrot, tomato, and lemon.",
        meals=(_L, _D),
        cuisines=("mediterranean",),
        diets=("vegetarian", "vegan", "mediterranean", "high_protein", "light"),
        minutes=35,
        ingredients=(
            _ing("lentils", "lentil", "dal", "daal"),
            _ing("onion", "onions", "red onion", "yellow onion"),
            _ing("carrot", "carrots"),
            _ing("tomato", "tomatoes"),
            _ing("garlic", "garlic cloves"),
            _ing("lemon", "lemons", "lemon juice"),
        ),
        steps=(
            "Sauté onion, carrot, garlic, and tomato in olive oil.",
            "Add lentils and water or broth, then simmer until tender.",
            "Finish with lemon juice, salt, and pepper.",
        ),
    ),
    _recipe(
        "tomato-cucumber-feta-salad",
        "Tomato cucumber feta salad",
        "A crisp salad with tomato, cucumber, feta, and lemon.",
        meals=(_L, _D),
        cuisines=("mediterranean",),
        diets=("vegetarian", "mediterranean", "light"),
        minutes=10,
        ingredients=(
            _ing("tomato", "tomatoes", "cherry tomatoes"),
            _ing("cucumber", "cucumbers"),
            _ing("feta", "feta cheese"),
            _ing("lemon", "lemons", "lemon juice"),
        ),
        steps=(
            "Chop the tomato and cucumber and crumble the feta.",
            "Toss with lemon juice, olive oil, salt, and pepper.",
        ),
    ),
    _recipe(
        "avocado-egg-toast",
        "Avocado egg toast",
        "Toast topped with avocado, egg, and a squeeze of lemon.",
        meals=(_B, _L),
        cuisines=("mediterranean", "american"),
        diets=("vegetarian", "mediterranean", "high_protein"),
        minutes=10,
        ingredients=(
            _ing("bread", "toast", "sourdough", "whole wheat bread", "whole-grain bread"),
            _ing("avocado", "avocados"),
            _ing("eggs", "egg"),
            _ing("lemon", "lemons", "lemon juice"),
        ),
        steps=(
            "Toast the bread and mash the avocado with lemon juice and salt.",
            "Top with a fried or poached egg and black pepper.",
        ),
    ),
    _recipe(
        "banana-oat-pancakes",
        "Banana oat pancakes",
        "Small pancakes made from banana, oats, milk, and egg.",
        meals=(_B,),
        cuisines=("american",),
        diets=("vegetarian", "light"),
        minutes=15,
        ingredients=(
            _ing("banana", "bananas"),
            _ing("oats", "oatmeal", "rolled oats"),
            _ing("milk", "almond milk", "soy milk", "oat milk"),
            _ing("eggs", "egg"),
        ),
        steps=(
            "Mash the banana and mix with oats, milk, and egg.",
            "Cook small pancakes in a lightly oiled pan until golden.",
        ),
    ),
    _recipe(
        "chicken-rice-bowl",
        "Lemon chicken rice bowl",
        "Chicken and rice with cucumber, tomato, and yogurt.",
        meals=(_L, _D),
        cuisines=("mediterranean", "american"),
        diets=("mediterranean", "high_protein"),
        minutes=30,
        ingredients=(
            _ing("chicken", "chicken breast", "chicken thigh"),
            _ing("rice", "basmati rice", "brown rice", "white rice"),
            _ing("cucumber", "cucumbers"),
            _ing("tomato", "tomatoes"),
            _ing("lemon", "lemons", "lemon juice"),
            _ing("yogurt", "yoghurt", "greek yogurt", "curd"),
        ),
        steps=(
            "Cook the chicken with lemon, salt, and pepper; slice it.",
            "Serve over rice with cucumber, tomato, and a spoon of yogurt.",
        ),
    ),
    _recipe(
        "lemon-fish-vegetables",
        "Lemon fish with vegetables",
        "Fish with potato, tomato, zucchini, and lemon.",
        meals=(_D,),
        cuisines=("mediterranean",),
        diets=("mediterranean", "high_protein"),
        minutes=30,
        ingredients=(
            _ing("fish", "salmon", "cod", "tilapia", "white fish", "tuna"),
            _ing("potato", "potatoes", "baby potatoes"),
            _ing("tomato", "tomatoes"),
            _ing("zucchini", "zucchinis", "courgette"),
            _ing("lemon", "lemons", "lemon juice"),
        ),
        steps=(
            "Roast the potato, zucchini, and tomato with olive oil and salt.",
            "Add the fish and lemon slices and cook until the fish flakes.",
        ),
    ),
    _recipe(
        "roasted-vegetable-quinoa-bowl",
        "Roasted vegetable quinoa bowl",
        "Quinoa with roasted bell pepper, zucchini, chickpeas, and lemon.",
        meals=(_L, _D),
        cuisines=("mediterranean",),
        diets=("vegetarian", "vegan", "mediterranean", "high_protein", "light"),
        minutes=30,
        ingredients=(
            _ing(
                "quinoa",
            ),
            _ing("chickpeas", "chickpea", "garbanzo beans", "garbanzo"),
            _ing("bell pepper", "capsicum", "bell peppers", "red pepper", "green pepper"),
            _ing("zucchini", "zucchinis", "courgette"),
            _ing("lemon", "lemons", "lemon juice"),
        ),
        steps=(
            "Cook the quinoa and roast the chickpeas, bell pepper, and zucchini.",
            "Toss together with lemon juice, olive oil, salt, and pepper.",
        ),
    ),
    _recipe(
        "overnight-oats-banana",
        "Overnight oats with banana",
        "Oats soaked with milk and topped with banana.",
        meals=(_B,),
        cuisines=("american",),
        diets=("vegetarian", "light"),
        minutes=5,
        ingredients=(
            _ing("oats", "oatmeal", "rolled oats"),
            _ing("milk", "almond milk", "soy milk", "oat milk"),
            _ing("banana", "bananas"),
            _ing(
                "honey",
            ),
        ),
        steps=(
            "Mix oats and milk in a jar and refrigerate overnight.",
            "Top with sliced banana and a little honey before eating.",
        ),
    ),
    _recipe(
        "tomato-cheese-toast",
        "Tomato cheese toast",
        "Toast with tomato and melted cheese.",
        meals=(_B, _L),
        cuisines=("mediterranean", "american"),
        diets=("vegetarian", "mediterranean", "light"),
        minutes=5,
        ingredients=(
            _ing("bread", "toast", "sourdough", "whole wheat bread", "whole-grain bread"),
            _ing("tomato", "tomatoes"),
            _ing("cheese", "cheddar", "mozzarella", "swiss cheese"),
        ),
        steps=(
            "Toast the bread and top with sliced tomato and cheese.",
            "Warm until the cheese melts and finish with black pepper.",
        ),
    ),
    _recipe(
        "fruit-yogurt-bowl",
        "Fruit yogurt bowl",
        "Yogurt with banana and berries.",
        meals=(_B,),
        cuisines=("american", "mediterranean"),
        diets=("vegetarian", "mediterranean", "high_protein", "light"),
        minutes=5,
        ingredients=(
            _ing("yogurt", "yoghurt", "greek yogurt", "curd"),
            _ing("banana", "bananas"),
            _ing(
                "berries",
                "berry",
                "strawberry",
                "strawberries",
                "blueberry",
                "blueberries",
                "raspberry",
                "raspberries",
                "blackberry",
                "blackberries",
                "mixed berries",
            ),
        ),
        steps=(
            "Spoon the yogurt into a bowl.",
            "Top with sliced banana and berries.",
        ),
    ),
)

_RECIPES_BY_ID = {recipe.recipe_id: recipe for recipe in RECIPES}

# Common restrictions are expanded so "dairy" or "nuts" behave intuitively.
AVOID_GROUPS: dict[str, tuple[str, ...]] = {
    "dairy": ("milk", "yogurt", "cheese", "feta", "paneer", "butter", "cream", "ghee"),
    "nuts": (
        "almond",
        "almonds",
        "walnut",
        "walnuts",
        "cashew",
        "cashews",
        "pistachio",
        "pistachios",
        "peanut",
        "peanuts",
        "pecan",
        "pecans",
        "hazelnut",
        "hazelnuts",
    ),
    "peanuts": ("peanut", "peanuts", "peanut butter"),
    "gluten": (
        "bread",
        "pasta",
        "flour",
        "tortilla",
        "couscous",
        "bulgur",
        "wheat",
        "barley",
        "oats",
    ),
    "eggs": ("egg", "eggs"),
    "soy": ("soy", "tofu", "edamame", "soy sauce"),
    "fish": ("fish", "salmon", "cod", "tilapia", "tuna"),
    "meat": ("chicken", "beef", "pork", "lamb", "turkey", "meat"),
}


def _normalize(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


def _contains_term(text: str, term: str) -> bool:
    normalized_text = _normalize(text)
    normalized_term = _normalize(term)
    if not normalized_term:
        return False
    return (
        re.search(
            rf"(?<![a-z0-9]){re.escape(normalized_term)}(?![a-z0-9])",
            normalized_text,
        )
        is not None
    )


def _avoid_terms(avoid_ingredients: list[str]) -> list[str]:
    terms: list[str] = []
    for raw in avoid_ingredients:
        cleaned = _normalize(raw)
        if not cleaned:
            continue
        terms.append(cleaned)
        terms.extend(AVOID_GROUPS.get(cleaned, ()))
    return list(dict.fromkeys(terms))


def _recipe_conflicts_with_avoid(recipe: Recipe, avoid_terms: list[str]) -> bool:
    if not avoid_terms:
        return False
    haystacks = [recipe.title, recipe.description]
    for ingredient in recipe.ingredients:
        haystacks.extend(ingredient.match_terms)
    return any(_contains_term(haystack, term) for haystack in haystacks for term in avoid_terms)


def _matches_preferences(
    recipe: Recipe,
    preferences: MealPreferences,
    *,
    meal: MealType | None,
) -> bool:
    if preferences.diet is not MealDiet.ANY and preferences.diet.value not in recipe.diet_tags:
        return False
    if preferences.cuisines and not any(c in recipe.cuisines for c in preferences.cuisines):
        return False
    if meal is not None:
        if meal not in recipe.meal_types:
            return False
    elif not any(meal_type in recipe.meal_types for meal_type in preferences.meal_types):
        return False
    if recipe.prep_minutes > preferences.max_prep_minutes:
        return False
    if _recipe_conflicts_with_avoid(recipe, _avoid_terms(preferences.avoid_ingredients)):
        return False
    return True


def _usable_inventory(inventory: list[InventoryItem], today: date) -> list[InventoryItem]:
    usable: list[InventoryItem] = []
    for item in inventory:
        if item.status in (ItemStatus.CONSUMED, ItemStatus.WASTED):
            continue
        if not item.identified or item.pending_question is not None:
            continue
        if item.expires_at is not None and item.expires_at < today:
            continue
        usable.append(item)
    return usable


def _days_until(item: InventoryItem, today: date) -> int | None:
    if item.expires_at is None:
        return None
    return (item.expires_at - today).days


def _match_ingredient(
    ingredient: RecipeIngredient,
    items: list[InventoryItem],
) -> InventoryItem | None:
    matches = [
        item
        for item in items
        if any(_contains_term(item.name, term) for term in ingredient.match_terms)
    ]
    if not matches:
        return None

    def sort_key(item: InventoryItem) -> tuple[bool, date, str]:
        return (item.expires_at is None, item.expires_at or date.max, item.name.lower())

    return sorted(matches, key=sort_key)[0]


def _recipe_coverage(
    recipe: Recipe,
    items: list[InventoryItem],
    today: date,
) -> tuple[list[MealIdeaUse], list[str]]:
    uses: list[MealIdeaUse] = []
    missing: list[str] = []
    for ingredient in recipe.ingredients:
        matched = _match_ingredient(ingredient, items)
        if matched is None:
            missing.append(ingredient.display)
        else:
            uses.append(
                MealIdeaUse(
                    ingredient=ingredient.display,
                    item_id=matched.id,
                    item_name=matched.name,
                    days_until_expiry=_days_until(matched, today),
                )
            )
    return uses, missing


def _to_idea(recipe: Recipe, uses: list[MealIdeaUse], missing: list[str]) -> MealIdea:
    return MealIdea(
        recipe_id=recipe.recipe_id,
        title=recipe.title,
        description=recipe.description,
        meal_types=list(recipe.meal_types),
        cuisines=list(recipe.cuisines),
        diet_tags=sorted(recipe.diet_tags),
        prep_minutes=recipe.prep_minutes,
        uses=uses,
        missing_ingredients=missing,
        steps=list(recipe.steps),
    )


def suggest_meal_ideas(
    inventory: list[InventoryItem],
    preferences: MealPreferences,
    *,
    today: date,
    limit: int = 3,
    meal: MealType | None = None,
) -> list[MealIdea]:
    """Return up to ``limit`` grounded recipe ideas ranked by fit and urgency."""
    if limit < 1:
        return []
    items = _usable_inventory(inventory, today)
    if not items:
        return []

    scored: list[tuple[float, int, MealIdea]] = []
    for recipe in RECIPES:
        if not _matches_preferences(recipe, preferences, meal=meal):
            continue
        uses, missing = _recipe_coverage(recipe, items, today)
        matched = len(uses)
        if matched == 0:
            continue
        coverage = matched / len(recipe.ingredients)
        if matched < 2 and coverage < 0.6:
            continue
        urgency = sum(
            (4 - max(use.days_until_expiry, 0)) * 2
            for use in uses
            if use.days_until_expiry is not None and use.days_until_expiry <= 3
        )
        score = coverage * 100 + urgency - len(missing) * 3
        scored.append((score, -recipe.prep_minutes, _to_idea(recipe, uses, missing)))

    scored.sort(key=lambda entry: (-entry[0], -entry[1], entry[2].title.lower()))
    results = [entry[2] for entry in scored]
    strong = [
        idea
        for idea, (_, _, _) in zip(results, scored, strict=True)
        if len(idea.uses) >= 2
        and len(idea.uses) / (len(idea.uses) + len(idea.missing_ingredients)) >= 0.5
    ]
    if strong:
        return strong[:limit]
    return results[:limit]


def recipe_by_id(recipe_id: str) -> Recipe | None:
    return _RECIPES_BY_ID.get(recipe_id)


def missing_ingredients_for_recipe(
    recipe: Recipe,
    inventory: list[InventoryItem],
    *,
    today: date,
) -> list[str]:
    items = _usable_inventory(inventory, today)
    _, missing = _recipe_coverage(recipe, items, today)
    return missing
