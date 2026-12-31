"""Deterministic rules for inventory state transitions."""

import re
from dataclasses import dataclass, field
from datetime import date
from uuid import uuid4

from escence.presets import estimate_expiry
from escence.schemas import (
    ExpirySource,
    InventoryItem,
    ItemAmountLeft,
    ItemStatus,
    ObservedItem,
    ScanResult,
    StorageKind,
    StorageLocation,
    today_utc,
    utc_now,
)


@dataclass(slots=True)
class DiffResult:
    """Updated inventory items plus warnings raised by deterministic rules."""

    items: list[InventoryItem]
    warnings: list[str] = field(default_factory=list)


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


def _make_item_label(obs: ObservedItem, used_labels: set[str]) -> str:
    name_slug = _singularize(_slug(obs.name)) or "item"
    base = f"{_category_prefix(obs.category)}_{name_slug}"
    suffix = 1
    while f"{base}_{suffix:02d}" in used_labels:
        suffix += 1
    return f"{base}_{suffix:02d}"


def _is_resolved(item: InventoryItem) -> bool:
    return item.status in (ItemStatus.CONSUMED, ItemStatus.WASTED)


def process_scan(
    current_items: list[InventoryItem],
    scan_result: ScanResult,
    scan_id: str,
    *,
    location: StorageLocation,
    location_kind: StorageKind | None = None,
    today: date | None = None,
) -> DiffResult:
    """Apply deterministic inventory rules for one scan covering a storage location.

    Rules:
    1. Misses alone never consume an item; it stays `UNSEEN` and `missed_scans`
       keeps counting.
    2. Only items assigned to the scanned `location` can be missed.
    3. `empty_spot` or `narrated_finished` on a valid `item_id` consumes that
       item wherever it is stored.
    4. A seen item becomes `PRESENT`, resets misses, and moves to the scanned
       location.
    5. New seen items are added in the scanned location. Seen observations with
       a resolved or unknown `item_id` become new items with a warning.
    6. A scan with no usable observations leaves inventory unchanged and
       returns a warning.
    """
    current_date = today or today_utc()
    if location_kind is None:
        try:
            location_kind = StorageKind(location.value)
        except ValueError:
            location_kind = StorageKind.PANTRY
    warnings: list[str] = []
    resolved_labels = {item.label for item in current_items if _is_resolved(item)}
    active_labels = {item.label for item in current_items if not _is_resolved(item)}
    observations_by_label = {
        obs.item_id: obs for obs in scan_result.observations if obs.item_id
    }

    new_observations: list[ObservedItem] = []
    for obs in scan_result.observations:
        if obs.item_id is None:
            if obs.empty_spot or obs.narrated_finished:
                warnings.append(
                    "Ignored empty_spot/narrated_finished observation without item_id."
                )
            elif obs.seen:
                new_observations.append(obs)
            continue

        if obs.item_id in active_labels:
            continue

        if obs.seen:
            new_observations.append(obs)
        elif obs.empty_spot or obs.narrated_finished:
            warnings.append(
                f"Ignored observation for unknown or resolved item_id '{obs.item_id}'."
            )

    has_actionable_existing = any(
        obs.item_id in active_labels
        and (obs.seen or obs.empty_spot or obs.narrated_finished)
        for obs in scan_result.observations
    )
    if not new_observations and not has_actionable_existing:
        if not warnings:
            warnings.append("No usable observations in scan; inventory unchanged.")
        return DiffResult(
            items=[item.model_copy(deep=True) for item in current_items],
            warnings=warnings,
        )

    updated_items: list[InventoryItem] = []

    for current_item in current_items:
        item = current_item.model_copy(deep=True)

        if _is_resolved(item):
            updated_items.append(item)
            continue

        obs = observations_by_label.get(item.label)

        if obs and (obs.empty_spot or obs.narrated_finished):
            item.status = ItemStatus.CONSUMED
            item.resolved_at = current_date
            item.updated_at = utc_now()
        elif obs and obs.seen:
            item.status = ItemStatus.PRESENT
            item.missed_scans = 0
            item.last_seen_scan_id = scan_id
            item.storage_location = location
            if obs.location:
                item.position_note = obs.location

            expires_at, storage_tip = estimate_expiry(
                name=item.name,
                bought_at=item.bought_at,
                observed_expires_at=obs.observed_expires_at,
                location_kind=location_kind,
            )
            if obs.observed_expires_at is not None:
                item.expires_at = expires_at
                item.expiry_source = ExpirySource.LABEL
            elif item.expiry_source is ExpirySource.LABEL and item.expires_at is not None:
                pass
            elif expires_at:
                item.expires_at = expires_at
                item.expiry_source = ExpirySource.ESTIMATE
            if storage_tip:
                item.storage_tip = storage_tip
            if obs.quantity_note:
                item.quantity_note = obs.quantity_note
            if obs.brand is not None:
                item.brand = obs.brand
            if obs.amount_left is not ItemAmountLeft.UNKNOWN:
                item.amount_left = obs.amount_left
            item.identified = obs.identified
            item.updated_at = utc_now()
        elif item.storage_location == location:
            item.missed_scans += 1
            item.status = ItemStatus.UNSEEN
            item.updated_at = utc_now()

        updated_items.append(item)

    used_labels = {item.label for item in updated_items}
    seen_new_keys: set[tuple[str, str]] = set()
    for obs in new_observations:
        key = (_slug(obs.name), _slug(obs.category or ""))
        if key in seen_new_keys:
            continue
        seen_new_keys.add(key)

        new_label = _make_item_label(obs, used_labels)
        if obs.item_id is not None:
            reason = "resolved" if obs.item_id in resolved_labels else "unknown"
            warnings.append(
                f"Seen observation for {reason} item_id '{obs.item_id}' "
                f"created new item '{new_label}'."
            )

        expires_at, storage_tip = estimate_expiry(
            name=obs.name,
            bought_at=current_date,
            observed_expires_at=obs.observed_expires_at,
            location_kind=location_kind,
        )
        expiry_source = None
        if obs.observed_expires_at is not None:
            expiry_source = ExpirySource.LABEL
        elif expires_at is not None:
            expiry_source = ExpirySource.ESTIMATE
        new_item = InventoryItem(
            id=str(uuid4()),
            label=new_label,
            name=obs.name,
            brand=obs.brand,
            category=obs.category,
            storage_location=location,
            position_note=obs.location,
            quantity_note=obs.quantity_note,
            identified=obs.identified,
            amount_left=obs.amount_left,
            status=ItemStatus.PRESENT,
            last_seen_scan_id=scan_id,
            bought_at=current_date,
            expires_at=expires_at,
            expiry_source=expiry_source,
            storage_tip=storage_tip,
        )
        updated_items.append(new_item)
        used_labels.add(new_label)

    return DiffResult(items=updated_items, warnings=warnings)
