"""Default shelf-life windows and storage tips for common vegetables (v1)."""

from dataclasses import dataclass
from datetime import date, timedelta


@dataclass(frozen=True, slots=True)
class ProducePreset:
    shelf_life_days: int
    storage_tip: str  # fridge | outside_dry | outside_wet


# Baseline estimates when no visible use-by or sell-by date is detected.
VEG_PRESETS: dict[str, ProducePreset] = {
    "tomato": ProducePreset(14, "outside_dry"),
    "onion": ProducePreset(30, "outside_dry"),
    "potato": ProducePreset(30, "outside_dry"),
    "garlic": ProducePreset(30, "outside_dry"),
    "spinach": ProducePreset(5, "fridge"),
    "lettuce": ProducePreset(7, "fridge"),
    "cilantro": ProducePreset(7, "outside_wet"),
    "parsley": ProducePreset(7, "outside_wet"),
    "carrot": ProducePreset(21, "fridge"),
    "broccoli": ProducePreset(7, "fridge"),
    "cucumber": ProducePreset(7, "fridge"),
    "bell pepper": ProducePreset(10, "fridge"),
    "zucchini": ProducePreset(7, "fridge"),
    "mushroom": ProducePreset(5, "fridge"),
    "avocado": ProducePreset(5, "outside_dry"),
    "lemon": ProducePreset(21, "fridge"),
    "lime": ProducePreset(21, "fridge"),
    "ginger": ProducePreset(21, "fridge"),
}


def lookup_preset(name: str) -> ProducePreset | None:
    """Match an item name against VEG_PRESETS (exact or substring, singular-friendly)."""
    normalized = " ".join(name.lower().split())
    if normalized in VEG_PRESETS:
        return VEG_PRESETS[normalized]
    for key, preset in VEG_PRESETS.items():
        if key in normalized:
            return preset
    return None


def estimate_expiry(
    name: str,
    bought_at: date,
    observed_expires_at: date | None = None,
) -> tuple[date | None, str | None]:
    """Return ``(expires_at, storage_tip)`` preferring any visible label date."""
    preset = lookup_preset(name)
    storage_tip = preset.storage_tip if preset else None
    if observed_expires_at is not None:
        return observed_expires_at, storage_tip
    if preset is None:
        return None, None
    return bought_at + timedelta(days=preset.shelf_life_days), storage_tip
