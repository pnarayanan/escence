"""Deterministic rules for inventory state transitions."""

from escence.presets import estimate_expiry
from escence.schemas import (
    InventoryItem,
    ItemStatus,
    ObservedItem,
    ScanResult,
    today_utc,
    utc_now,
)


def process_scan(
    current_items: list[InventoryItem],
    scan_result: ScanResult,
    scan_id: str,
) -> list[InventoryItem]:
    """
    Applies deterministic rules to transition item states based on a new scan result.
    Returns the updated list of inventory items.

    Rules:
    1. **Seen** -> `PRESENT` (reset `missed_scans = 0`).
    2. **First miss** -> `UNSEEN`.
    3. **Second consecutive miss**, empty spot, or narrated finish -> `CONSUMED`.
    4. **New items** found in scan are added as `PRESENT`.

    Args:
        current_items: The current list of items in inventory.
        scan_result: The results from the recent model scan.
        scan_id: The ID of the scan being processed.

    Returns:
        A list of updated (and potentially new) inventory items.
    """
    # 1. Map observations for easy lookup.
    # observations_by_id will contain items that the model successfully matched to an existing ID.
    observations_by_id: dict[str, ObservedItem] = {
        obs.item_id: obs
        for obs in scan_result.observations
        if obs.item_id and obs.seen
    }

    # To handle "new" items, we also need to identify which observations don't have an ID.
    new_observations = [
        obs for obs in scan_result.observations if not obs.item_id and obs.seen
    ]

    # 2. Prepare the updated list
    updated_items: list[InventoryItem] = []

    # TRACKER for new items already added in this scan to prevent duplicates.
    # Key: the generated ID.
    processed_new_ids: set[str] = set()

    # 3. Process existing items
    # First, check for any global signals that items are gone.
    scan_has_empty_spots = any(obs.empty_spot for obs in scan_result.observations)
    scan_has_narrated_finish = any(obs.narrated_finished for obs in scan_result.observations)

    for current_item in current_items:
        item = current_item.model_copy(deep=True)

        # If the item is already resolved (CONSUMED or WASTED), it shouldn't change.
        if item.status in (ItemStatus.CONSUMED, ItemStatus.WASTED):
            updated_items.append(item)
            continue

        obs = observations_by_id.get(item.id)

        if obs:
            if obs.empty_spot or obs.narrated_finished:
                item.status = ItemStatus.CONSUMED
                item.resolved_at = today_utc()
            else:
                # ITEM WAS SEEN
                item.status = ItemStatus.PRESENT
                item.missed_scans = 0
                item.last_seen_scan_id = scan_id

                # Update expiry and storage if observed
                expires_at, storage_tip = estimate_expiry(
                    name=item.name,
                    bought_at=item.bought_at,
                    observed_expires_at=obs.observed_expires_at,
                )
                if expires_at:
                    item.expires_at = expires_at
                if storage_tip:
                    item.storage_tip = storage_tip

                # Update other fields from observation
                if obs.location:
                    item.location = obs.location
                if obs.quantity_note:
                    item.quantity_note = obs.quantity_note

            item.updated_at = utc_now()
        else:
            # ITEM NOT SEEN
            item.missed_scans += 1

            # Rule: Second consecutive miss OR empty spot detected OR narrated finish.
            if item.missed_scans >= 2 or scan_has_empty_spots or scan_has_narrated_finish:
                item.status = ItemStatus.CONSUMED
                item.resolved_at = today_utc()
            else:
                item.status = ItemStatus.UNSEEN
            item.updated_at = utc_now()

        updated_items.append(item)

    # 4. Handle new items
    for obs in new_observations:
        # Generate a deterministic ID for the new item based on name.
        # We use a prefix to distinguish new items from pre-known ones if necessary,
        # but for simplicity we'll just use the name.
        new_id = f"new_{obs.name.lower().replace(' ', '_').replace('-', '_')}"
        
        if new_id in processed_new_ids:
            continue
        
        if any(i.id == new_id for i in updated_items):
            continue
            
        # Calculate initial expiry and storage tip using presets.
        expires_at, storage_tip = estimate_expiry(
            name=obs.name,
            bought_at=today_utc(),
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
            expires_at=expires_at,
            storage_tip=storage_tip,
        )
        
        updated_items.append(new_item)
        processed_new_ids.add(new_id)

    return updated_items
