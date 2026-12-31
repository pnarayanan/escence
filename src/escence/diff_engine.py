"""Deterministic rules for inventory state transitions."""

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from uuid import uuid4

from escence.presets import estimate_expiry, lookup_preset
from escence.schemas import (
    ExpirySource,
    InventoryItem,
    ItemAmountLeft,
    ItemStatus,
    ObservedItem,
    ResolvedBy,
    ScanResult,
    StorageKind,
    StorageLocation,
    today_utc,
    utc_now,
)

MISS_INTERVAL = timedelta(hours=12)


@dataclass(slots=True)
class DiffResult:
    """Updated inventory items plus warnings and shopping-list side effects."""

    items: list[InventoryItem]
    warnings: list[str] = field(default_factory=list)
    shopping_clear_names: list[str] = field(default_factory=list)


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


def _food_key(name: str) -> str:
    preset = lookup_preset(name)
    if preset is not None:
        return preset.name.lower()
    words = re.findall(r"[a-z]+", name.lower())
    singular = [_singularize(word) for word in words]
    return " ".join(singular) or _slug(name)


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


def _location_kind(
    location: StorageLocation | None,
    location_kinds: dict[str, StorageKind] | None,
    fallback: StorageKind,
) -> StorageKind:
    if location is None:
        return fallback
    if location_kinds and location.value in location_kinds:
        return location_kinds[location.value]
    try:
        return StorageKind(location.value)
    except ValueError:
        return fallback


def _shopping_ignored(name: str, identified: bool) -> bool:
    if not identified:
        return True
    preset = lookup_preset(name)
    canonical = preset.name.lower() if preset else name.lower()
    return "leftover" in canonical


def process_scan(
    current_items: list[InventoryItem],
    scan_result: ScanResult,
    scan_id: str,
    *,
    location: StorageLocation,
    location_kind: StorageKind | None = None,
    location_kinds: dict[str, StorageKind] | None = None,
    today: date | None = None,
    now: datetime | None = None,
) -> DiffResult:
    """Apply deterministic inventory rules for one scan covering a storage location."""
    current_date = today or today_utc()
    scan_time = now or utc_now()
    if location_kind is None:
        location_kind = _location_kind(location, location_kinds, StorageKind.PANTRY)
    warnings: list[str] = []
    shopping_clear_names: list[str] = []
    active_items = [item for item in current_items if not _is_resolved(item)]
    active_by_label = {item.label: item for item in active_items}
    resolved_labels = {item.label for item in current_items if _is_resolved(item)}
    active_labels = set(active_by_label)

    # Rule 1: match forgotten IDs when exactly one unmatched active item of the same
    # food exists in the scanned location.
    matched_labels = {
        obs.item_id
        for obs in scan_result.observations
        if obs.item_id is not None and obs.item_id in active_labels
    }
    observations: list[ObservedItem] = []
    for obs in scan_result.observations:
        matched = obs
        if obs.item_id is None and obs.seen:
            key = _food_key(obs.name)
            candidates = [
                item
                for item in active_items
                if item.label not in matched_labels
                and item.storage_location == location
                and _food_key(item.name) == key
            ]
            if len(candidates) == 1:
                matched = obs.model_copy(update={"item_id": candidates[0].label})
                matched_labels.add(candidates[0].label)
        observations.append(matched)

    observations_by_label = {obs.item_id: obs for obs in observations if obs.item_id}
    new_observations: list[ObservedItem] = []
    for obs in observations:
        if obs.item_id is None:
            if obs.empty_spot or obs.narrated_finished:
                warnings.append("Ignored empty_spot/narrated_finished observation without item_id.")
            elif obs.seen:
                new_observations.append(obs)
            continue

        if obs.item_id in active_labels:
            continue

        if obs.seen:
            new_observations.append(obs)
        elif obs.empty_spot or obs.narrated_finished:
            warnings.append(f"Ignored observation for unknown or resolved item_id '{obs.item_id}'.")

    has_actionable_existing = any(
        obs.item_id in active_labels and (obs.seen or obs.empty_spot or obs.narrated_finished)
        for obs in observations
    )
    if not new_observations and not has_actionable_existing:
        if not warnings:
            warnings.append("No usable observations in scan; inventory unchanged.")
        return DiffResult(
            items=[item.model_copy(deep=True) for item in current_items], warnings=warnings
        )

    # Rule 2: ignore misses if the scan saw less than half of what we expected there.
    expected_in_location = [item for item in active_items if item.storage_location == location]
    observed_existing_in_location = {
        obs.item_id
        for obs in observations
        if obs.item_id in active_labels
        and active_by_label[obs.item_id].storage_location == location
        and (obs.seen or obs.empty_spot or obs.narrated_finished)
    }
    partial = bool(expected_in_location) and (
        len(observed_existing_in_location) * 2 < len(expected_in_location)
    )
    if partial:
        warnings.append(
            f"Partial view: saw {len(observed_existing_in_location)} of "
            f"{len(expected_in_location)} expected items in {location.value}; "
            "nothing marked missing."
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
            item.resolved_by = ResolvedBy.SCAN
            item.pending_question = None
            item.updated_at = scan_time
        elif obs and obs.seen:
            previous_location = item.storage_location
            previous_kind = _location_kind(
                previous_location,
                location_kinds,
                StorageKind.PANTRY,
            )
            moved = previous_location is not None and previous_location != location
            label_later = (
                obs.observed_expires_at is not None
                and item.expires_at is not None
                and obs.observed_expires_at >= item.expires_at + timedelta(days=3)
            )
            low_to_full = (
                item.amount_left is ItemAmountLeft.LOW and obs.amount_left is ItemAmountLeft.FULL
            )
            new_purchase = label_later or low_to_full
            if new_purchase:
                item.bought_at = current_date
                shopping_clear_names.append(item.name)

            item.status = ItemStatus.PRESENT
            item.missed_scans = 0
            item.last_missed_at = None
            item.resolved_at = None
            item.resolved_by = None
            item.pending_question = None
            item.last_seen_scan_id = scan_id
            item.storage_location = location
            if obs.location:
                item.position_note = obs.location

            if obs.observed_expires_at is not None:
                expires_at, storage_tip = estimate_expiry(
                    name=item.name,
                    bought_at=item.bought_at,
                    observed_expires_at=obs.observed_expires_at,
                    location_kind=location_kind,
                )
                item.expires_at = expires_at
                item.expiry_source = ExpirySource.LABEL
            elif new_purchase:
                expires_at, storage_tip = estimate_expiry(
                    name=item.name,
                    bought_at=current_date,
                    location_kind=location_kind,
                )
                item.expires_at = expires_at
                item.expiry_source = ExpirySource.ESTIMATE if expires_at else None
            elif item.expiry_source is ExpirySource.LABEL and item.expires_at is not None:
                _, storage_tip = estimate_expiry(
                    name=item.name,
                    bought_at=item.bought_at,
                    location_kind=location_kind,
                )
            elif (
                moved
                and previous_kind is StorageKind.FREEZER
                and location_kind is StorageKind.FRIDGE
            ):
                preset = lookup_preset(item.name)
                days = min(3, preset.days_for(StorageKind.FRIDGE)) if preset else 3
                item.expires_at = current_date + timedelta(days=days)
                item.expiry_source = ExpirySource.ESTIMATE
                storage_tip = preset.storage_tip if preset else item.storage_tip
            elif (
                moved
                and previous_kind is StorageKind.FRIDGE
                and location_kind is StorageKind.FREEZER
            ):
                item.bought_at = current_date
                expires_at, storage_tip = estimate_expiry(
                    name=item.name,
                    bought_at=current_date,
                    location_kind=StorageKind.FREEZER,
                )
                item.expires_at = expires_at
                item.expiry_source = ExpirySource.ESTIMATE if expires_at else None
            else:
                expires_at, storage_tip = estimate_expiry(
                    name=item.name,
                    bought_at=item.bought_at,
                    location_kind=location_kind,
                )
                if expires_at is not None:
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
            item.updated_at = scan_time
        elif item.storage_location == location and not partial:
            threshold = 3 if location_kind in (StorageKind.FREEZER, StorageKind.PANTRY) else 2
            should_count = (
                item.last_missed_at is None or scan_time - item.last_missed_at >= MISS_INTERVAL
            )
            if should_count:
                item.missed_scans += 1
                item.last_missed_at = scan_time
                item.updated_at = scan_time
                if item.missed_scans >= threshold:
                    if item.expires_at is not None and item.expires_at < current_date:
                        item.status = ItemStatus.UNSEEN
                        item.pending_question = "used_or_tossed"
                    else:
                        item.status = ItemStatus.CONSUMED
                        item.resolved_at = current_date
                        item.resolved_by = ResolvedBy.SCAN
                        item.pending_question = None
                else:
                    item.status = ItemStatus.UNSEEN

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
        if not _shopping_ignored(obs.name, obs.identified):
            shopping_clear_names.append(obs.name)

    return DiffResult(
        items=updated_items,
        warnings=warnings,
        shopping_clear_names=shopping_clear_names,
    )
