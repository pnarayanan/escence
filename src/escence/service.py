"""Shared application service layer used by the CLI and API."""

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import psycopg

from escence import db, recipes
from escence.adapters.base import ScanAdapter
from escence.adapters.registry import build_adapter, resolve_tier_config
from escence.config import AppConfig, load_config, load_dotenv
from escence.diff_engine import process_scan
from escence.presets import lookup_preset
from escence.pricing import apply_usage_cost
from escence.schemas import (
    Digest,
    InventoryItem,
    ItemAmountLeft,
    ItemStatus,
    MealIdea,
    MealPreferences,
    MealType,
    ResolvedBy,
    ScanArtifact,
    ScanRecord,
    ScanRequest,
    ScanResult,
    ScanStatus,
    ScanTier,
    ShoppingListItem,
    ShoppingStatus,
    StorageKind,
    StorageLocation,
    UsageLog,
    normalize_location_name,
    utc_now,
)
from escence.storage import (
    ObjectStorage,
    StorageError,
    UploadTarget,
    scan_raw_response_key,
    scan_video_key,
)

logger = logging.getLogger(__name__)

MAX_LOCATION_NAME_LENGTH = 60


class ItemNotFoundError(LookupError):
    """Raised when an inventory item does not exist."""


class MealRecipeNotFoundError(LookupError):
    """Raised when a curated recipe id does not exist."""


class LocationAlreadyExistsError(ValueError):
    """Raised when a household already has a location with that name."""


class ActiveScanError(ValueError):
    """Raised when a household already has an in-flight scan."""


class ScanQuotaExceededError(ValueError):
    """Raised when a household has reached its daily scan limit."""


class ScanUploadNotFoundError(ValueError):
    """Raised when a queued scan's uploaded object is missing."""


class InvalidUploadError(ValueError):
    """Raised when an uploaded object fails size or content checks."""


class GlobalScanBudgetError(ValueError):
    """Raised when the global daily scan or spend limit is reached."""


@dataclass(slots=True)
class ScanOutcome:
    """Result of a completed scan, including persisted state changes."""

    scan_id: str
    raw_response_path: Path
    scan: ScanRecord
    result: ScanResult
    usage: UsageLog
    items: list[InventoryItem]


def _load_config(config_path: str | Path | None = None) -> AppConfig:
    load_dotenv()
    return load_config(config_path)


def _make_scan_id() -> str:
    return str(uuid4())


def _save_raw_json(scans_dir: Path, scan_id: str, raw_response: dict) -> Path:
    out_path = scans_dir / scan_id / "raw_response.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(raw_response, indent=2, ensure_ascii=False) + "\n"
    out_path.write_text(text, encoding="utf-8")
    return out_path


def _is_active(item: InventoryItem) -> bool:
    return item.status not in (ItemStatus.CONSUMED, ItemStatus.WASTED)


def list_locations(
    *,
    household_id: str,
    config_path: str | Path | None = None,
) -> list[str]:
    """Return the household's configured storage location names."""
    _load_config(config_path)
    conn = db.connect()
    try:
        with db.household_transaction(conn, household_id):
            return db.list_locations(conn, household_id)
    finally:
        conn.close()


def list_locations_with_kinds(
    *,
    household_id: str,
    config_path: str | Path | None = None,
) -> list[tuple[str, StorageKind]]:
    """Return the household's locations paired with their storage kinds."""
    _load_config(config_path)
    conn = db.connect()
    try:
        with db.household_transaction(conn, household_id):
            return db.list_locations_with_kinds(conn, household_id)
    finally:
        conn.close()


def normalize_timezone(name: str) -> str:
    """Validate an IANA timezone name."""
    candidate = (name or "").strip()
    if not candidate:
        raise ValueError("Timezone is required")
    try:
        ZoneInfo(candidate)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(f"Unknown timezone '{candidate}'") from exc
    return candidate


def today_in_timezone(timezone: str) -> date:
    """Return the current date in the household's timezone."""
    return datetime.now(UTC).astimezone(ZoneInfo(timezone)).date()


def local_day_start_utc(now: datetime, timezone: str) -> datetime:
    """Return the UTC instant when the current local day began."""
    local_now = now.astimezone(ZoneInfo(timezone))
    local_start = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
    return local_start.astimezone(UTC)


def get_household_timezone(
    *,
    household_id: str,
    config_path: str | Path | None = None,
) -> str:
    """Read the household's configured timezone."""
    _load_config(config_path)
    conn = db.connect()
    try:
        with db.household_transaction(conn, household_id):
            return db.get_household_timezone(conn, household_id)
    finally:
        conn.close()


def update_household_name(
    name: str,
    *,
    household_id: str,
    config_path: str | Path | None = None,
) -> str:
    """Set a friendly household display name."""
    cleaned = " ".join(name.split())
    if not cleaned:
        raise ValueError("Household name is required")
    if len(cleaned) > 60:
        raise ValueError("Household name is too long")
    _load_config(config_path)
    conn = db.connect()
    try:
        with db.household_transaction(conn, household_id):
            db.update_household_name(conn, household_id, cleaned)
            return cleaned
    finally:
        conn.close()


def update_household_timezone(
    timezone: str,
    *,
    household_id: str,
    auto: bool = False,
    config_path: str | Path | None = None,
) -> str:
    """Set household timezone; auto-detection only replaces the UTC default."""
    normalized = normalize_timezone(timezone)
    _load_config(config_path)
    conn = db.connect()
    try:
        with db.household_transaction(conn, household_id):
            current = db.get_household_timezone(conn, household_id)
            if auto and current != "UTC":
                return current
            if current != normalized:
                db.update_household_timezone(conn, household_id, normalized)
            return normalized
    finally:
        conn.close()


def location_exists(
    name: str,
    *,
    household_id: str,
    config_path: str | Path | None = None,
) -> bool:
    """Check whether a normalized location name belongs to the household."""
    normalized = normalize_location_name(name)
    if not normalized:
        return False
    return normalized in list_locations(
        household_id=household_id,
        config_path=config_path,
    )


def create_location(
    name: str,
    *,
    household_id: str,
    kind: StorageKind = StorageKind.PANTRY,
    config_path: str | Path | None = None,
) -> str:
    """Create a household-defined storage location and return its normalized name."""
    normalized = normalize_location_name(name)
    if not normalized:
        raise ValueError("Location name must contain letters or numbers")
    if len(normalized) > MAX_LOCATION_NAME_LENGTH:
        raise ValueError("Location name is too long")
    _load_config(config_path)
    conn = db.connect()
    try:
        with db.household_transaction(conn, household_id):
            created = db.insert_location(conn, household_id, normalized, kind)
    finally:
        conn.close()
    if not created:
        raise LocationAlreadyExistsError(normalized)
    return normalized


def _safe_video_filename(video_name: str) -> str:
    original = Path(video_name or "upload.mp4").name
    suffix = Path(original).suffix.lower()
    stem = "".join(char if char.isalnum() or char in "._-" else "_" for char in Path(original).stem)
    return f"{uuid4().hex[:12]}_{stem or 'upload'}{suffix}"


def _check_global_scan_budget(conn: psycopg.Connection, cfg: AppConfig) -> None:
    daily_count, daily_spend = db.global_scan_usage_today(conn)
    if daily_count >= cfg.api.global_daily_scan_limit:
        raise GlobalScanBudgetError("Global daily scan limit reached")
    cap = cfg.api.global_daily_spend_cap_usd
    if cap is not None and daily_spend >= cap:
        raise GlobalScanBudgetError("Global daily spend cap reached")


def create_queued_scan(
    *,
    household_id: str,
    location: StorageLocation,
    video_name: str,
    content_type: str,
    tier: ScanTier = ScanTier.ROUTINE,
    provider: str | None = None,
    note: str | None = None,
    storage: ObjectStorage,
    upload_url_ttl_seconds: int = 900,
    daily_scan_limit: int = 10,
    config_path: str | Path | None = None,
    config: AppConfig | None = None,
) -> tuple[ScanRecord, UploadTarget]:
    """Create an AWAITING_UPLOAD scan and return a short-lived direct upload target."""
    cfg = config or _load_config(config_path)
    scan_id = str(uuid4())
    created_at = utc_now()
    filename = _safe_video_filename(video_name)
    video_key = scan_video_key(household_id, scan_id, filename)
    raw_key = scan_raw_response_key(household_id, scan_id)
    upload = storage.presign_put(
        video_key,
        content_type=content_type,
        expires_in=upload_url_ttl_seconds,
    )
    record = ScanRecord(
        scan_id=scan_id,
        video_path=video_key,
        raw_response_path=raw_key,
        tier=tier,
        location=location,
        provider=provider,
        note=note,
        status=ScanStatus.AWAITING_UPLOAD,
        created_at=created_at,
        updated_at=created_at,
    )
    conn = db.connect()
    try:
        try:
            with db.household_transaction(conn, household_id):
                db.expire_stale_scans(conn, household_id, upload_url_ttl_seconds)
                _check_global_scan_budget(conn, cfg)
                household_timezone = db.get_household_timezone(conn, household_id)
                start_of_day = local_day_start_utc(created_at, household_timezone)
                if db.count_scans_since(conn, household_id, start_of_day) >= daily_scan_limit:
                    raise ScanQuotaExceededError("Daily scan limit reached")
                if db.has_active_scan(conn, household_id):
                    raise ActiveScanError("A scan is already in progress")
                db.insert_scan(conn, household_id, record)
        except psycopg.errors.UniqueViolation as exc:
            raise ActiveScanError("A scan is already in progress") from exc
    finally:
        conn.close()
    return record, upload


def complete_queued_scan(
    scan_id: str,
    *,
    household_id: str,
    max_upload_bytes: int,
    storage: ObjectStorage,
    config_path: str | Path | None = None,
) -> ScanRecord | None:
    """Verify the uploaded object and enqueue the scan exactly once."""
    _load_config(config_path)
    conn = db.connect()
    try:
        with db.household_transaction(conn, household_id):
            scan = db.get_scan(conn, household_id, scan_id)
        if scan is None:
            return None
        if scan.status is not ScanStatus.AWAITING_UPLOAD:
            return scan

        info = storage.head(scan.video_path)
        if info is None:
            raise ScanUploadNotFoundError("Uploaded video not found")
        if info.size <= 0 or info.size > max_upload_bytes:
            raise InvalidUploadError("Uploaded video size is not allowed")
        if info.content_type and not info.content_type.lower().startswith("video/"):
            raise InvalidUploadError("Uploaded file must be a video")

        with db.household_transaction(conn, household_id):
            current = db.get_scan(conn, household_id, scan_id)
            if current is None:
                return None
            if current.status is not ScanStatus.AWAITING_UPLOAD:
                return current
            queued = current.model_copy(
                update={
                    "status": ScanStatus.QUEUED,
                    "error": None,
                    "updated_at": utc_now(),
                }
            )
            db.update_scan(conn, household_id, queued)
            db.insert_job(conn, household_id, scan_id)
            return queued
    finally:
        conn.close()


def load_scan_artifact(
    scan_record: ScanRecord,
    storage: ObjectStorage,
) -> ScanArtifact | None:
    """Load a completed worker artifact from object storage, if present."""
    if not scan_record.raw_response_path:
        return None
    payload = storage.get_json(scan_record.raw_response_path)
    if payload is None:
        return None
    try:
        return ScanArtifact.model_validate(payload)
    except ValueError:
        return None


def _shopping_name_key(name: str) -> tuple[str, str]:
    display = " ".join(name.split())
    normalized = normalize_location_name(display)
    return display, normalized


def _should_suggest_shopping(name: str, identified: bool) -> bool:
    if not identified:
        return False
    preset = lookup_preset(name)
    canonical = (preset.name if preset is not None else name).lower()
    return "leftover" not in canonical


def _suggest_shopping(
    conn: psycopg.Connection,
    household_id: str,
    name: str,
    *,
    identified: bool = True,
    source_item_id: str | None = None,
    last_outcome: str | None = None,
    manual: bool = False,
) -> ShoppingListItem | None:
    if not manual and not _should_suggest_shopping(name, identified):
        return None
    display, normalized = _shopping_name_key(name)
    if not normalized:
        return None
    existing = db.get_open_shopping_item(conn, household_id, normalized)
    if existing is not None:
        return existing
    if not manual and db.was_shopping_dismissed_since(
        conn,
        household_id,
        normalized,
        utc_now() - timedelta(days=14),
    ):
        return None
    return db.insert_shopping_item(
        conn,
        household_id,
        name=display,
        normalized_name=normalized,
        source_item_id=source_item_id,
        last_outcome=last_outcome,
    )


def _clear_shopping_for_names(
    conn: psycopg.Connection,
    household_id: str,
    names: list[str],
) -> None:
    seen: set[str] = set()
    for name in names:
        _, normalized = _shopping_name_key(name)
        if normalized and normalized not in seen:
            seen.add(normalized)
            db.delete_open_shopping_for_name(conn, household_id, normalized)


def apply_scan_to_inventory(
    conn: psycopg.Connection,
    *,
    household_id: str,
    scan: ScanRecord,
    result: ScanResult,
    location_kind: StorageKind,
    location_kinds: dict[str, StorageKind],
    today: date,
    now: datetime | None = None,
) -> tuple[ScanResult, list[InventoryItem]]:
    """Apply one scan result to inventory, events, and shopping list in a transaction.

    Callers must have an active household RLS transaction and must persist scan
    status/job completion separately.
    """
    latest_items = db.list_items(conn, household_id)
    latest_by_id = {item.id: item for item in latest_items}
    protected_ids = {
        item.id
        for item in latest_items
        if item.last_user_action_at is not None and item.last_user_action_at > scan.created_at
    }
    protected_labels = {latest_by_id[item_id].label for item_id in protected_ids}
    scan_result = result
    if protected_labels:
        scan_result = result.model_copy(
            update={
                "observations": [
                    obs for obs in result.observations if obs.item_id not in protected_labels
                ]
            }
        )
    if scan.location is None:
        raise ValueError("Scan has no storage location")
    diff = process_scan(
        latest_items,
        scan_result,
        scan.scan_id,
        location=scan.location,
        location_kind=location_kind,
        location_kinds=location_kinds,
        today=today,
        now=now,
    )
    final_items: list[InventoryItem] = []
    changed_pairs: list[tuple[InventoryItem | None, InventoryItem]] = []
    for item in diff.items:
        if item.id in protected_ids:
            final_items.append(latest_by_id[item.id])
            continue
        final_items.append(item)
        previous = latest_by_id.get(item.id)
        if previous is None or previous.model_dump() != item.model_dump():
            db.upsert_item(conn, household_id, item)
            db.insert_item_event(
                conn,
                household_id,
                item.id,
                item.status,
                old_status=previous.status if previous else None,
                reason="scan",
                scan_id=scan.scan_id,
            )
            changed_pairs.append((previous, item))

    _clear_shopping_for_names(conn, household_id, diff.shopping_clear_names)
    for previous, item in changed_pairs:
        if previous is not None and previous.status not in (
            ItemStatus.CONSUMED,
            ItemStatus.WASTED,
        ):
            if item.status in (ItemStatus.CONSUMED, ItemStatus.WASTED):
                _suggest_shopping(
                    conn,
                    household_id,
                    item.name,
                    identified=item.identified,
                    source_item_id=item.id,
                    last_outcome="wasted" if item.status is ItemStatus.WASTED else "used",
                )
            elif (
                previous.amount_left is not ItemAmountLeft.LOW
                and item.amount_left is ItemAmountLeft.LOW
            ):
                _suggest_shopping(
                    conn,
                    household_id,
                    item.name,
                    identified=item.identified,
                    source_item_id=item.id,
                    last_outcome="low",
                )
    updated_result = result.model_copy(update={"warnings": [*result.warnings, *diff.warnings]})
    return updated_result, final_items


def list_shopping_items(
    *,
    household_id: str,
    statuses: tuple[ShoppingStatus, ...] = (ShoppingStatus.OPEN,),
    config_path: str | Path | None = None,
) -> list[ShoppingListItem]:
    _load_config(config_path)
    conn = db.connect()
    try:
        with db.household_transaction(conn, household_id):
            return db.list_shopping_items(conn, household_id, statuses=statuses)
    finally:
        conn.close()


def add_shopping_item(
    name: str,
    *,
    household_id: str,
    config_path: str | Path | None = None,
) -> ShoppingListItem:
    cleaned = " ".join(name.split())
    if not cleaned:
        raise ValueError("Shopping item name is required")
    if len(cleaned) > 80:
        raise ValueError("Shopping item name is too long")
    _load_config(config_path)
    conn = db.connect()
    try:
        with db.household_transaction(conn, household_id):
            created = _suggest_shopping(
                conn,
                household_id,
                cleaned,
                manual=True,
            )
            if created is None:
                raise ValueError("Could not add shopping item")
            return created
    finally:
        conn.close()


def update_shopping_item(
    item_id: str,
    status: ShoppingStatus,
    *,
    household_id: str,
    config_path: str | Path | None = None,
) -> ShoppingListItem | None:
    if status not in (ShoppingStatus.PURCHASED, ShoppingStatus.DISMISSED):
        raise ValueError("Shopping item can only be marked purchased or dismissed")
    _load_config(config_path)
    conn = db.connect()
    try:
        with db.household_transaction(conn, household_id):
            return db.update_shopping_status(conn, household_id, item_id, status)
    finally:
        conn.close()


def get_meal_preferences(
    *,
    household_id: str,
    config_path: str | Path | None = None,
) -> MealPreferences:
    _load_config(config_path)
    conn = db.connect()
    try:
        with db.household_transaction(conn, household_id):
            stored = db.get_meal_preferences(conn, household_id)
            return stored or MealPreferences()
    finally:
        conn.close()


def update_meal_preferences(
    preferences: MealPreferences,
    *,
    household_id: str,
    config_path: str | Path | None = None,
) -> MealPreferences:
    _load_config(config_path)
    conn = db.connect()
    try:
        with db.household_transaction(conn, household_id):
            return db.upsert_meal_preferences(conn, household_id, preferences)
    finally:
        conn.close()


def suggest_meal_ideas(
    *,
    household_id: str,
    meal: MealType | None = None,
    limit: int = 3,
    today: date | None = None,
    config_path: str | Path | None = None,
) -> list[MealIdea]:
    _load_config(config_path)
    conn = db.connect()
    try:
        with db.household_transaction(conn, household_id):
            items = db.list_items(conn, household_id)
            preferences = db.get_meal_preferences(conn, household_id) or MealPreferences()
            timezone = db.get_household_timezone(conn, household_id)
    finally:
        conn.close()
    current_date = today or today_in_timezone(timezone)
    return recipes.suggest_meal_ideas(
        items,
        preferences,
        today=current_date,
        limit=limit,
        meal=meal,
    )


def add_missing_recipe_ingredients(
    recipe_id: str,
    *,
    household_id: str,
    today: date | None = None,
    config_path: str | Path | None = None,
) -> list[ShoppingListItem]:
    recipe = recipes.recipe_by_id(recipe_id)
    if recipe is None:
        raise MealRecipeNotFoundError(recipe_id)
    _load_config(config_path)
    conn = db.connect()
    try:
        with db.household_transaction(conn, household_id):
            items = db.list_items(conn, household_id)
            timezone = db.get_household_timezone(conn, household_id)
            current_date = today or today_in_timezone(timezone)
            missing = recipes.missing_ingredients_for_recipe(
                recipe,
                items,
                today=current_date,
            )
            added: list[ShoppingListItem] = []
            seen: set[str] = set()
            for name in missing:
                entry = _suggest_shopping(conn, household_id, name, manual=True)
                if entry is not None and entry.id not in seen:
                    seen.add(entry.id)
                    added.append(entry)
            return added
    finally:
        conn.close()


def _scan_artifact_keys(scans: list[ScanRecord]) -> list[str]:
    keys: list[str] = []
    for scan in scans:
        if scan.video_path:
            keys.append(scan.video_path)
        if scan.raw_response_path:
            keys.append(scan.raw_response_path)
    return keys


def _delete_scan_files(
    scans: list[ScanRecord],
    cfg: AppConfig,
    object_storage: ObjectStorage | None,
) -> None:
    if cfg.storage.backend == "r2":
        if object_storage is None:
            raise StorageError("Scan storage is not configured")
        for key in _scan_artifact_keys(scans):
            object_storage.delete(key)
        return
    for scan in scans:
        for raw_path in (scan.video_path, scan.raw_response_path):
            if raw_path:
                path = Path(raw_path)
                if path.is_file():
                    path.unlink()


def delete_scan(
    scan_id: str,
    *,
    household_id: str,
    storage: ObjectStorage | None = None,
    config_path: str | Path | None = None,
) -> bool:
    """Delete one completed/failed scan and its stored artifacts."""
    cfg = _load_config(config_path)
    conn = db.connect()
    try:
        with db.household_transaction(conn, household_id):
            scan = db.get_scan(conn, household_id, scan_id)
        if scan is None:
            return False
        if scan.status in (
            ScanStatus.AWAITING_UPLOAD,
            ScanStatus.QUEUED,
            ScanStatus.PROCESSING,
        ):
            raise ActiveScanError("Active scans cannot be deleted")
        _delete_scan_files([scan], cfg, storage)
        with db.household_transaction(conn, household_id):
            return db.delete_scan(conn, household_id, scan_id)
    finally:
        conn.close()


def delete_household(
    household_id: str,
    *,
    storage: ObjectStorage | None = None,
    config_path: str | Path | None = None,
) -> bool:
    """Delete a household, all its data, and stored scan artifacts."""
    cfg = _load_config(config_path)
    conn = db.connect()
    try:
        with db.household_transaction(conn, household_id):
            scans = db.list_scans(conn, household_id)
        _delete_scan_files(scans, cfg, storage)
        with db.household_transaction(conn, household_id):
            return db.delete_household(conn, household_id)
    finally:
        conn.close()


def clear_household_data(
    household_id: str,
    *,
    storage: ObjectStorage | None = None,
    config_path: str | Path | None = None,
) -> None:
    """Clear inventory, scans, videos, usage logs, jobs, and shopping list.

    The household, memberships, locations, pending invites, and meal preferences
    are preserved. Active scans must finish before the kitchen can be cleared.
    """
    cfg = _load_config(config_path)
    conn = db.connect()
    try:
        with db.household_transaction(conn, household_id):
            scans = db.list_scans(conn, household_id)
        if any(
            scan.status
            in (
                ScanStatus.AWAITING_UPLOAD,
                ScanStatus.QUEUED,
                ScanStatus.PROCESSING,
            )
            for scan in scans
        ):
            raise ActiveScanError("Wait for the active scan to finish before clearing")
        _delete_scan_files(scans, cfg, storage)
        with db.household_transaction(conn, household_id):
            db.clear_household_data(conn, household_id)
    finally:
        conn.close()


def delete_account(
    user_id: str,
    *,
    household_id: str | None = None,
    storage: ObjectStorage | None = None,
    config_path: str | Path | None = None,
) -> bool:
    """Delete a user account, transferring ownership or deleting sole-member households."""
    cfg = _load_config(config_path)
    conn = db.connect()
    try:
        memberships: list[dict[str, str]] = []
        households_to_delete: list[str] = []
        scans_to_delete: list[ScanRecord] = []
        with conn.transaction():
            conn.execute("SELECT set_config('app.user_id', %s, true)", (user_id,))
            conn.execute("SELECT set_config('app.household_id', '', true)")
            rows = conn.execute(
                """
                SELECT household_id, role
                FROM memberships
                WHERE user_id = %s
                """,
                (user_id,),
            ).fetchall()
            memberships = [
                {"household_id": str(row["household_id"]), "role": row["role"]} for row in rows
            ]
            for membership in memberships:
                hid = membership["household_id"]
                conn.execute("SELECT set_config('app.household_id', %s, true)", (hid,))
                other = conn.execute(
                    """
                    SELECT count(*) AS count
                    FROM memberships
                    WHERE household_id = %s AND user_id <> %s
                    """,
                    (hid, user_id),
                ).fetchone()
                if int(other["count"]) == 0:
                    households_to_delete.append(hid)
                    scans_to_delete.extend(db.list_scans(conn, hid))
        _delete_scan_files(scans_to_delete, cfg, storage)
        with conn.transaction():
            conn.execute("SELECT set_config('app.user_id', %s, true)", (user_id,))
            for hid in households_to_delete:
                conn.execute("SELECT set_config('app.household_id', %s, true)", (hid,))
                db.delete_household(conn, hid)
            for membership in memberships:
                hid = membership["household_id"]
                if hid in households_to_delete:
                    continue
                conn.execute("SELECT set_config('app.household_id', %s, true)", (hid,))
                if membership["role"] == "owner":
                    conn.execute(
                        """
                        UPDATE memberships
                        SET role = 'owner'
                        WHERE household_id = %s
                          AND user_id = (
                              SELECT user_id
                              FROM memberships
                              WHERE household_id = %s AND user_id <> %s
                              ORDER BY created_at ASC, user_id ASC
                              LIMIT 1
                          )
                        """,
                        (hid, hid, user_id),
                    )
                conn.execute(
                    """
                    UPDATE item_events
                    SET user_id = NULL
                    WHERE household_id = %s AND user_id = %s
                    """,
                    (hid, user_id),
                )
                conn.execute(
                    """
                    DELETE FROM memberships
                    WHERE household_id = %s AND user_id = %s
                    """,
                    (hid, user_id),
                )
            conn.execute("SELECT set_config('app.household_id', '', true)")
            return db.delete_user(conn, user_id)
    finally:
        conn.close()


def run_retention_cleanup(
    *,
    storage: ObjectStorage | None = None,
    now=None,
    batch_size: int = 100,
    config_path: str | Path | None = None,
    config: AppConfig | None = None,
) -> int:
    """Delete videos older than the retention window and mark them deleted."""
    cfg = config or _load_config(config_path)
    cutoff = (now or utc_now()) - timedelta(days=cfg.retention.video_days)
    conn = db.connect()
    deleted = 0
    try:
        while True:
            targets = db.list_expired_scan_videos(conn, cutoff, batch_size)
            if not targets:
                break
            progressed = 0
            for target in targets:
                scan_id = str(target["scan_id"])
                household_id = str(target["household_id"])
                video_path = str(target["video_path"])
                try:
                    if cfg.storage.backend == "r2":
                        if storage is None:
                            raise StorageError("Scan storage is not configured")
                        storage.delete(video_path)
                    else:
                        path = Path(video_path)
                        if path.is_file():
                            path.unlink()
                except Exception:
                    logger.exception("Could not delete expired video for scan %s", scan_id)
                    continue
                with db.household_transaction(conn, household_id):
                    scan = db.get_scan(conn, household_id, scan_id)
                    if scan is not None and scan.video_deleted_at is None:
                        now_dt = utc_now()
                        updated = scan.model_copy(
                            update={
                                "video_deleted_at": now_dt,
                                "updated_at": now_dt,
                            }
                        )
                        db.update_scan(conn, household_id, updated)
                        deleted += 1
                        progressed += 1
            if progressed == 0:
                break
    finally:
        conn.close()
    return deleted


def run_scan(
    video_path: Path,
    *,
    household_id: str,
    location: StorageLocation,
    user_id: str | None = None,
    tier: ScanTier = ScanTier.ROUTINE,
    provider: str | None = None,
    note: str | None = None,
    config_path: str | Path | None = None,
    adapter: ScanAdapter | None = None,
    on_status: Callable[[str], None] | None = None,
) -> ScanOutcome:
    """Run one video scan, update inventory state, and persist telemetry."""
    if not video_path.is_file():
        raise FileNotFoundError(f"Video file not found: {video_path}")

    cfg = _load_config(config_path)
    tier_cfg = resolve_tier_config(cfg.tiers, cfg.fallbacks, tier, provider)
    active_adapter = adapter or build_adapter(tier_cfg.provider)

    scan_id = _make_scan_id()
    scan_started_at = utc_now()
    record = ScanRecord(
        scan_id=scan_id,
        video_path=str(video_path),
        tier=tier,
        location=location,
        provider=provider,
        note=note,
        status=ScanStatus.PROCESSING,
        created_at=scan_started_at,
        updated_at=scan_started_at,
    )

    conn = db.connect()
    raw_path: Path | None = None
    completed: ScanRecord | None = None
    result: ScanResult | None = None
    final_items: list[InventoryItem] = []

    try:
        with db.household_transaction(conn, household_id, user_id):
            _check_global_scan_budget(conn, cfg)
            db.insert_scan(conn, household_id, record)

        with db.household_transaction(conn, household_id, user_id):
            current_items = db.list_items(conn, household_id)
            location_kind = db.get_location_kind(conn, household_id, location.value)
            location_kinds = dict(db.list_locations_with_kinds(conn, household_id))
            household_timezone = db.get_household_timezone(conn, household_id)

        active_items = [item for item in current_items if _is_active(item)]
        request = ScanRequest(
            scan_id=scan_id,
            video_path=str(video_path),
            location=location,
            tier=tier,
            narration_notes=note,
            inventory_items=active_items,
        )
        if on_status is not None:
            on_status(
                f"[{scan_id}] Uploading and analyzing {video_path} "
                f"with {tier_cfg.provider}/{tier_cfg.model}..."
            )
        output = active_adapter.run_scan(request, tier_cfg)
        output.usage = apply_usage_cost(output.usage, cfg.pricing)

        # Usage is recorded immediately after the provider responds, even if
        # saving the result fails later.
        with db.household_transaction(conn, household_id, user_id):
            db.add_usage_log(conn, household_id, output.usage)

        raw_path = _save_raw_json(cfg.storage.scans_dir, scan_id, output.raw_response)

        with db.household_transaction(conn, household_id, user_id):
            result, final_items = apply_scan_to_inventory(
                conn,
                household_id=household_id,
                scan=record,
                result=output.result,
                location_kind=location_kind,
                location_kinds=location_kinds,
                today=today_in_timezone(household_timezone),
            )
            completed = record.model_copy(
                update={
                    "raw_response_path": str(raw_path),
                    "status": ScanStatus.COMPLETED,
                    "transcript": result.transcript,
                    "warnings": list(result.warnings),
                    "updated_at": utc_now(),
                }
            )
            db.update_scan(conn, household_id, completed)
    except Exception as exc:
        try:
            with db.household_transaction(conn, household_id, user_id):
                failed = record.model_copy(
                    update={
                        "status": ScanStatus.FAILED,
                        "error": str(exc),
                        "updated_at": utc_now(),
                    }
                )
                db.update_scan(conn, household_id, failed)
        except Exception:
            pass
        raise
    finally:
        conn.close()

    assert raw_path is not None
    assert completed is not None
    assert result is not None
    return ScanOutcome(
        scan_id=scan_id,
        raw_response_path=raw_path,
        scan=completed,
        result=result,
        usage=output.usage,
        items=final_items,
    )


def list_scans(
    limit: int | None = None,
    *,
    household_id: str,
    config_path: str | Path | None = None,
) -> list[ScanRecord]:
    """Return scans newest-first, optionally truncated to a limit."""
    if limit is not None and limit < 1:
        raise ValueError("limit must be at least 1")
    _load_config(config_path)
    conn = db.connect()
    try:
        with db.household_transaction(conn, household_id):
            scans = list(reversed(db.list_scans(conn, household_id)))
    finally:
        conn.close()
    return scans[:limit] if limit is not None else scans


def get_scan(
    scan_id: str,
    *,
    household_id: str,
    config_path: str | Path | None = None,
) -> ScanRecord | None:
    """Fetch one scan metadata record by ID."""
    _load_config(config_path)
    conn = db.connect()
    try:
        with db.household_transaction(conn, household_id):
            return db.get_scan(conn, household_id, scan_id)
    finally:
        conn.close()


def list_inventory(
    status: ItemStatus | None = None,
    *,
    household_id: str,
    config_path: str | Path | None = None,
) -> list[InventoryItem]:
    """Return inventory items for a household, optionally filtered by status."""
    _load_config(config_path)
    conn = db.connect()
    try:
        with db.household_transaction(conn, household_id):
            return db.list_items(conn, household_id, status=status)
    finally:
        conn.close()


def resolve_item(
    item_id: str,
    status: ItemStatus,
    *,
    household_id: str,
    user_id: str | None = None,
    resolved_at: date | None = None,
    config_path: str | Path | None = None,
) -> InventoryItem:
    """Explicitly mark an item CONSUMED or WASTED."""
    if status not in (ItemStatus.CONSUMED, ItemStatus.WASTED):
        raise ValueError("status must be CONSUMED or WASTED")

    _load_config(config_path)
    conn = db.connect()
    try:
        with db.household_transaction(conn, household_id, user_id):
            item = db.get_item(conn, household_id, item_id)
            if item is None:
                raise ItemNotFoundError(item_id)
            now = utc_now()
            tz_name = db.get_household_timezone(conn, household_id)
            updated = item.model_copy(
                update={
                    "status": status,
                    "resolved_at": resolved_at or today_in_timezone(tz_name),
                    "resolved_by": ResolvedBy.USER,
                    "pending_question": None,
                    "last_missed_at": None,
                    "last_user_action_at": now,
                    "updated_at": now,
                }
            )
            db.upsert_item(conn, household_id, updated)
            db.insert_item_event(
                conn,
                household_id,
                updated.id,
                status,
                old_status=item.status,
                reason=f"user_{status.value.lower()}",
                user_id=user_id,
            )
            _suggest_shopping(
                conn,
                household_id,
                updated.name,
                identified=updated.identified,
                source_item_id=updated.id,
                last_outcome="wasted" if status is ItemStatus.WASTED else "used",
            )
            return updated
    finally:
        conn.close()


def confirm_item(
    item_id: str,
    *,
    household_id: str,
    user_id: str | None = None,
    config_path: str | Path | None = None,
) -> InventoryItem:
    """Confirm an existing item is still present and reset its miss count."""
    _load_config(config_path)
    conn = db.connect()
    try:
        with db.household_transaction(conn, household_id, user_id):
            item = db.get_item(conn, household_id, item_id)
            if item is None:
                raise ItemNotFoundError(item_id)
            auto_resolved = item.resolved_by is ResolvedBy.SCAN and item.status in (
                ItemStatus.CONSUMED,
                ItemStatus.WASTED,
            )
            if item.status in (ItemStatus.CONSUMED, ItemStatus.WASTED) and not auto_resolved:
                raise ValueError("Resolved items cannot be confirmed")
            now = utc_now()
            updated = item.model_copy(
                update={
                    "status": ItemStatus.PRESENT,
                    "missed_scans": 0,
                    "last_missed_at": None,
                    "resolved_at": None,
                    "resolved_by": None,
                    "pending_question": None,
                    "last_user_action_at": now,
                    "updated_at": now,
                }
            )
            db.upsert_item(conn, household_id, updated)
            db.insert_item_event(
                conn,
                household_id,
                updated.id,
                ItemStatus.PRESENT,
                old_status=item.status,
                reason="user_undo" if auto_resolved else "user_confirm",
                user_id=user_id,
            )
            if auto_resolved:
                db.delete_auto_shopping_for_item(conn, household_id, item.id)
            return updated
    finally:
        conn.close()


def build_digest(
    horizon_days: int = 3,
    *,
    household_id: str,
    config_path: str | Path | None = None,
    today: date | None = None,
) -> Digest:
    """Build the daily summary of UNSEEN and soon-to-expire items."""
    if horizon_days < 0:
        raise ValueError("horizon_days must be non-negative")

    _load_config(config_path)
    conn = db.connect()
    try:
        with db.household_transaction(conn, household_id):
            items = db.list_items(conn, household_id)
            household_timezone = db.get_household_timezone(conn, household_id)
    finally:
        conn.close()
    current_date = today or today_in_timezone(household_timezone)

    unseen = sorted(
        (item for item in items if item.status is ItemStatus.UNSEEN and item.identified),
        key=lambda item: item.label,
    )
    cutoff = current_date + timedelta(days=horizon_days)
    expiring_soon = sorted(
        (
            item
            for item in items
            if item.status not in (ItemStatus.CONSUMED, ItemStatus.WASTED)
            and item.identified
            and item.expires_at is not None
            and item.expires_at <= cutoff
        ),
        key=lambda item: (item.expires_at or date.max, item.label),
    )
    auto_resolved = sorted(
        (
            item
            for item in items
            if item.resolved_by is ResolvedBy.SCAN
            and item.resolved_at is not None
            and item.resolved_at >= current_date - timedelta(days=6)
        ),
        key=lambda item: (item.resolved_at or date.min, item.label),
        reverse=True,
    )
    questions = sorted(
        (
            item
            for item in items
            if item.pending_question is not None
            and item.status not in (ItemStatus.CONSUMED, ItemStatus.WASTED)
        ),
        key=lambda item: item.label,
    )
    return Digest(
        as_of=current_date,
        horizon_days=horizon_days,
        unseen=unseen,
        expiring_soon=expiring_soon,
        auto_resolved=auto_resolved,
        questions=questions,
    )


def get_usage(
    scan_id: str | None = None,
    *,
    household_id: str,
    config_path: str | Path | None = None,
) -> list[UsageLog]:
    """Return persisted provider usage telemetry for a household."""
    _load_config(config_path)
    conn = db.connect()
    try:
        with db.household_transaction(conn, household_id):
            return db.list_usage_logs(conn, household_id, scan_id=scan_id)
    finally:
        conn.close()
