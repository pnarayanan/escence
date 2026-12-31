"""Shelf-life estimates and storage tips for common groceries."""

import re
from dataclasses import dataclass, field
from datetime import date, timedelta

from escence.schemas import StorageKind


@dataclass(frozen=True, slots=True)
class ProducePreset:
    """Shelf-life estimates for one food, by storage kind."""

    name: str
    shelf_life_days: int
    storage_tip: str  # fridge | outside_dry | outside_wet
    by_storage: dict[StorageKind, int] = field(default_factory=dict)

    def days_for(self, kind: StorageKind | None) -> int:
        if kind is not None and kind in self.by_storage:
            return self.by_storage[kind]
        return self.shelf_life_days


def _preset(
    name: str,
    *,
    default: int,
    tip: str,
    fridge: int | None = None,
    freezer: int | None = None,
    pantry: int | None = None,
    counter: int | None = None,
) -> ProducePreset:
    return ProducePreset(
        name=name,
        shelf_life_days=default,
        storage_tip=tip,
        by_storage={
            StorageKind.FRIDGE: fridge if fridge is not None else default,
            StorageKind.FREEZER: freezer if freezer is not None else max(default, 90),
            StorageKind.PANTRY: pantry if pantry is not None else default,
            StorageKind.COUNTER: counter if counter is not None else default,
        },
    )


PRODUCE_PRESETS: dict[str, ProducePreset] = {
    # Vegetables
    "tomato": _preset(
        "Tomato", default=14, tip="outside_dry", fridge=14, freezer=180, pantry=7, counter=14
    ),
    "tomato paste": _preset(
        "Tomato paste", default=180, tip="outside_dry", fridge=14, freezer=90, pantry=180, counter=7
    ),
    "onion": _preset(
        "Onion", default=30, tip="outside_dry", fridge=30, freezer=180, pantry=30, counter=14
    ),
    "potato": _preset(
        "Potato", default=30, tip="outside_dry", fridge=30, freezer=180, pantry=30, counter=14
    ),
    "garlic": _preset(
        "Garlic", default=30, tip="outside_dry", fridge=60, freezer=180, pantry=30, counter=30
    ),
    "spinach": _preset(
        "Spinach", default=5, tip="fridge", fridge=5, freezer=180, pantry=2, counter=2
    ),
    "lettuce": _preset(
        "Lettuce", default=7, tip="fridge", fridge=7, freezer=60, pantry=2, counter=2
    ),
    "cabbage": _preset(
        "Cabbage", default=14, tip="fridge", fridge=14, freezer=120, pantry=5, counter=3
    ),
    "cilantro": _preset(
        "Cilantro", default=7, tip="outside_wet", fridge=7, freezer=60, pantry=2, counter=2
    ),
    "parsley": _preset(
        "Parsley", default=7, tip="outside_wet", fridge=7, freezer=60, pantry=2, counter=2
    ),
    "carrot": _preset(
        "Carrot", default=21, tip="fridge", fridge=21, freezer=180, pantry=7, counter=5
    ),
    "broccoli": _preset(
        "Broccoli", default=7, tip="fridge", fridge=7, freezer=180, pantry=3, counter=2
    ),
    "cucumber": _preset(
        "Cucumber", default=7, tip="fridge", fridge=7, freezer=60, pantry=3, counter=2
    ),
    "bell pepper": _preset(
        "Bell pepper", default=10, tip="fridge", fridge=10, freezer=180, pantry=5, counter=4
    ),
    "zucchini": _preset(
        "Zucchini", default=7, tip="fridge", fridge=7, freezer=120, pantry=4, counter=3
    ),
    "mushroom": _preset(
        "Mushroom", default=5, tip="fridge", fridge=5, freezer=120, pantry=2, counter=2
    ),
    "avocado": _preset(
        "Avocado", default=5, tip="outside_dry", fridge=7, freezer=120, pantry=3, counter=5
    ),
    "lemon": _preset(
        "Lemon", default=21, tip="fridge", fridge=21, freezer=120, pantry=10, counter=7
    ),
    "lime": _preset("Lime", default=21, tip="fridge", fridge=21, freezer=120, pantry=10, counter=7),
    "ginger": _preset(
        "Ginger", default=21, tip="fridge", fridge=21, freezer=180, pantry=14, counter=7
    ),
    "eggplant": _preset(
        "Eggplant", default=7, tip="fridge", fridge=7, freezer=180, pantry=3, counter=2
    ),
    "okra": _preset("Okra", default=7, tip="fridge", fridge=7, freezer=180, pantry=3, counter=2),
    "egg roll": _preset(
        "Egg roll", default=5, tip="fridge", fridge=5, freezer=180, pantry=2, counter=1
    ),
    "frozen vegetable": _preset(
        "Frozen vegetables", default=365, tip="freezer", fridge=2, freezer=365, pantry=1, counter=1
    ),
    "frozen meal": _preset(
        "Frozen meal", default=270, tip="freezer", fridge=2, freezer=270, pantry=1, counter=1
    ),
    "frozen food": _preset(
        "Frozen food", default=270, tip="freezer", fridge=2, freezer=270, pantry=1, counter=1
    ),
    # Fruit
    "banana": _preset(
        "Banana", default=7, tip="outside_dry", fridge=7, freezer=180, pantry=5, counter=7
    ),
    "apple": _preset(
        "Apple", default=28, tip="fridge", fridge=28, freezer=180, pantry=10, counter=7
    ),
    "orange": _preset(
        "Orange", default=21, tip="fridge", fridge=21, freezer=180, pantry=10, counter=7
    ),
    "pear": _preset(
        "Pear", default=7, tip="outside_dry", fridge=7, freezer=120, pantry=5, counter=4
    ),
    "mango": _preset(
        "Mango", default=5, tip="outside_dry", fridge=5, freezer=180, pantry=3, counter=4
    ),
    "grape": _preset("Grape", default=7, tip="fridge", fridge=7, freezer=120, pantry=3, counter=2),
    "strawberry": _preset(
        "Strawberry", default=4, tip="fridge", fridge=4, freezer=180, pantry=1, counter=1
    ),
    "blueberry": _preset(
        "Blueberry", default=7, tip="fridge", fridge=7, freezer=180, pantry=2, counter=2
    ),
    "pineapple": _preset(
        "Pineapple", default=5, tip="outside_dry", fridge=5, freezer=180, pantry=3, counter=5
    ),
    "grapefruit": _preset(
        "Grapefruit", default=14, tip="fridge", fridge=14, freezer=180, pantry=5, counter=5
    ),
    # Dairy & eggs
    "milk": _preset("Milk", default=7, tip="fridge", fridge=7, freezer=90, pantry=1, counter=7),
    "yogurt": _preset(
        "Yogurt", default=14, tip="fridge", fridge=14, freezer=90, pantry=1, counter=1
    ),
    "egg": _preset("Egg", default=28, tip="fridge", fridge=28, freezer=365, pantry=14, counter=14),
    "cheese": _preset(
        "Cheese", default=14, tip="fridge", fridge=14, freezer=180, pantry=2, counter=2
    ),
    "mozzarella": _preset(
        "Mozzarella", default=7, tip="fridge", fridge=7, freezer=90, pantry=1, counter=1
    ),
    "butter": _preset(
        "Butter", default=30, tip="fridge", fridge=30, freezer=270, pantry=7, counter=2
    ),
    # Meat, fish, meals and leftovers
    "meat": _preset("Meat", default=3, tip="fridge", fridge=3, freezer=180, pantry=1, counter=1),
    "chicken": _preset(
        "Chicken", default=2, tip="fridge", fridge=2, freezer=270, pantry=1, counter=1
    ),
    "fish": _preset("Fish", default=2, tip="fridge", fridge=2, freezer=180, pantry=1, counter=1),
    "leftover": _preset(
        "Leftovers", default=4, tip="fridge", fridge=4, freezer=90, pantry=1, counter=1
    ),
    # Bread, bakery and pantry staples
    "bread": _preset(
        "Bread", default=5, tip="outside_dry", fridge=7, freezer=90, pantry=5, counter=3
    ),
    "tea": _preset(
        "Tea", default=365, tip="outside_dry", fridge=365, freezer=365, pantry=365, counter=365
    ),
    "coffee": _preset(
        "Coffee", default=180, tip="outside_dry", fridge=180, freezer=365, pantry=180, counter=90
    ),
    "rice": _preset(
        "Rice", default=365, tip="outside_dry", fridge=365, freezer=365, pantry=365, counter=180
    ),
    "pasta": _preset(
        "Pasta", default=365, tip="outside_dry", fridge=365, freezer=365, pantry=365, counter=180
    ),
    "sauce": _preset(
        "Sauce", default=180, tip="outside_dry", fridge=14, freezer=90, pantry=180, counter=7
    ),
    "ketchup": _preset(
        "Ketchup", default=365, tip="outside_dry", fridge=180, freezer=365, pantry=365, counter=30
    ),
    "mustard": _preset(
        "Mustard", default=365, tip="outside_dry", fridge=365, freezer=365, pantry=365, counter=90
    ),
}

# Common package/container words that describe the container, not the food.
_CONTAINER_WORDS = {
    "bag",
    "bagged",
    "bags",
    "block",
    "blocks",
    "bottle",
    "bottled",
    "bottles",
    "box",
    "boxes",
    "bunch",
    "bunches",
    "can",
    "canned",
    "cans",
    "carton",
    "cartons",
    "clove",
    "cloves",
    "container",
    "containers",
    "head",
    "heads",
    "jar",
    "jarred",
    "jars",
    "loaf",
    "loaves",
    "of",
    "pack",
    "packet",
    "packets",
    "packs",
    "slice",
    "slices",
    "stick",
    "sticks",
    "tub",
    "tubs",
    "wedge",
    "wedges",
}


def _singularize(word: str) -> str:
    if word.endswith("ies") and len(word) > 3:
        return f"{word[:-3]}y"
    if word.endswith(("ches", "shes", "xes", "zes", "oes")) and len(word) > 3:
        return word[:-2]
    if word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _tokens(text: str) -> list[str]:
    lowered = text.lower()
    lowered = re.split(r"[,;]", lowered, maxsplit=1)[0]
    lowered = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", lowered)
    lowered = re.split(r"\bwith\b", lowered, maxsplit=1)[0]
    words = re.findall(r"[a-z]+", lowered)
    return [_singularize(word) for word in words if word not in _CONTAINER_WORDS and word.isalpha()]


_CATALOG_TOKENS: list[tuple[tuple[str, ...], ProducePreset]] = [
    (tuple(_tokens(key)), preset) for key, preset in PRODUCE_PRESETS.items()
]


def lookup_preset(name: str) -> ProducePreset | None:
    """Match a food phrase using whole words, plurals, and the longest match."""
    words = _tokens(name)
    if not words:
        return None
    best: tuple[int, int, int, ProducePreset] | None = None
    for key_words, preset in _CATALOG_TOKENS:
        if not key_words or len(key_words) > len(words):
            continue
        for start in range(len(words) - len(key_words) + 1):
            if tuple(words[start : start + len(key_words)]) != key_words:
                continue
            suffix = 1 if start + len(key_words) == len(words) else 0
            candidate = (len(key_words), suffix, start, preset)
            if best is None or candidate[:3] > best[:3]:
                best = candidate
    return best[3] if best else None


def estimate_expiry(
    name: str,
    bought_at: date,
    observed_expires_at: date | None = None,
    *,
    location_kind: StorageKind | None = None,
) -> tuple[date | None, str | None]:
    """Return ``(expires_at, storage_tip)`` preferring any visible label date."""
    preset = lookup_preset(name)
    storage_tip = preset.storage_tip if preset else None
    if observed_expires_at is not None:
        return observed_expires_at, storage_tip
    if preset is None:
        return None, None
    return bought_at + timedelta(days=preset.days_for(location_kind)), storage_tip
