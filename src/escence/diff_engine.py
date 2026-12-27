"""Deterministic rules for inventory state transitions."""

import re
from datetime import date

from escence.presets import estimate_expiry
from escence.schemas import (
    InventoryItem,
    ItemStatus,
    ObservedItem,
    ScanResult,
    today_utc,
    utc_now,
)


def _slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")


def _singularize(value: str) -> str:
    if value.endswith("ies") and len(value) > 3:
        return f"{value[:-3]}y"
    if value.endswith(("ches", "shes", "xes", "zes", "oes")) and len(value) > 3:
        return value[:-2]
    if value.endswith("s") and not value.endswith("ss"):
        return value[:-1]
    return value


def _category_prefix(category: str | None) -> str:
    normalized = _slug(category or "")
    if not normalized:
        return "item"
    if "vegetable" in normalized or normalized.startswith("veg"):
        return "veg"
    if "fruit" in normalized:
        return "fruit"
    if "dairy" in normalized or "egg" in normalized:
        return "dairy"
    return normalized


def _make_item_id(obs: ObservedItem, used_ids: set[str]) -> str:
    name_slug = _singularize(_slug(obs.name)) or "item"
    base = f"{_category_prefix(obs.category)}_{name_slug}"
    suffix = 1
    while f"{base}_{suffix:02d}" in used_ids:
        suffix += 1
    return f"{base}_{suffix:02d}"


def process_scan(
    current_items: list[InventoryItem],
    scan_result: ScanResult,
    scan_id: str,
    *,
    today: date | None = None,
) -> list[InventoryItem]:
    """
    Applies deterministic rules to transition item states based on a new scan result.
    Returns the updated list of inventory items.

    Rules:
    1. **Seen** -> `PRESENT` (reset `missed_scans = 0`).
    2. **First miss** -> `UNSEEN`.
    3. **Second consecutive miss**, empty spot, or narrated finish -> `CONSUMED`.
    4. **New items** found in scan are added as `PRESENT`.
    """
    current_date = today or today_utc()

    observations_by_id: dict[str, ObservedItem] = {
        obs.item_id: obs
        for obs in scan_result.observations
        if obs.item_id and obs.seen
    }
    new_observations = [
        obs for obs in scan_result.observations if not obs.item_id and obs.seen
    ]

    updated_items: list[InventoryItem] = []
    scan_has_empty_spots = any(obs.empty_spot for obs in scan_result.observations)
    scan_has_narrated_finish = any(obs.narrated_finished for obs in scan_result.observations)

    for current_item in current_items:
        item = current_item.model_copy(deep=True)

        if item.status in (ItemStatus.CONSUMED, ItemStatus.WASTED):
            updated_items.append(item)
            continue

        obs = observations_by_id.get(item.id)

        if obs:
            if obs.empty_spot or obs.narrated_finished:
                item.status = ItemStatus.CONSUMED
                item.resolved_at = current_date
            else:
                item.status = ItemStatus.PRESENT
                item.missed_scans = 0
                item.last_seen_scan_id = scan_id

                expires_at, storage_tip = estimate_expiry(
                    name=item.name,
                    bought_at=item.bought_at,
                    observed_expires_at=obs.observed_expires_at,
                )
                if expires_at:
                    item.expires_at = expires_at
                if storage_tip:
                    item.storage_tip = storage_tip

                if obs.location:
                    item.location = obs.location
                if obs.quantity_note:
                    item.quantity_note = obs.quantity_note

            item.updated_at = utc_now()
        else:
            item.missed_scans += 1

            if item.missed_scans >= 2 or scan_has_empty_spots or scan_has_narrated_finish:
                item.status = ItemStatus.CONSUMED
                item.resolved_at = current_date
            else:
                item.status = ItemStatus.UNSEEN
            item.updated_at = utc_now()

        updated_items.append(item)

    used_ids = {item.id for item in updated_items}
    seen_new_keys: set[tuple[str, str]] = set()
    for obs in new_observations:
        key = (_slug(obs.name), _slug(obs.category or ""))
        if key in seen_new_keys:
            continue
        seen_new_keys.add(key)

        new_id = _make_item_id(obs, used_ids)
        expires_at, storage_tip = estimate_expiry(
            name=obs.name,
            bought_at=current_date,
            observed_expires_at=obs.observed_expires_at,
        )
        new_item = InventoryItem(
            id=new_id,
            name=obs.name,
            category=obs.category,
            location=obs.location,
            quantity_note=obs.quantity_note,
            status=ItemStatus.PRESENT,
            last_seen_scan_id=scan_id,
            bought_at=current_date,
            expires_at=expires_at,
            storage_tip=storage_tip,
        )
        updated_items.append(new_item)
        used_ids.add(new_id)

    return updated_items
