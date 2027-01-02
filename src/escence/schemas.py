"""Pydantic v2 data models for Escence scans, inventory state, and usage logging."""

import re
from datetime import UTC, date, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


def normalize_location_name(value: str) -> str:
    """Normalize a household location name to a stable snake_case key."""
    return re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")


class _EscenceModel(BaseModel):
    """Shared base model with consistent whitespace stripping."""

    model_config = ConfigDict(str_strip_whitespace=True)


def utc_now() -> datetime:
    """Return the current UTC timestamp."""
    return datetime.now(UTC)


def today_utc() -> date:
    """Return today's date in UTC."""
    return utc_now().date()


class ItemStatus(StrEnum):
    PRESENT = "PRESENT"
    UNSEEN = "UNSEEN"
    CONSUMED = "CONSUMED"
    WASTED = "WASTED"


class ScanTier(StrEnum):
    ROUTINE = "routine"
    THOROUGH = "thorough"
    REANALYZE = "reanalyze"


class StorageKind(StrEnum):
    FRIDGE = "fridge"
    FREEZER = "freezer"
    PANTRY = "pantry"
    COUNTER = "counter"


class ExpirySource(StrEnum):
    LABEL = "label"
    ESTIMATE = "estimate"


class ItemAmountLeft(StrEnum):
    FULL = "full"
    SOME = "some"
    LOW = "low"
    UNKNOWN = "unknown"


class ResolvedBy(StrEnum):
    USER = "user"
    SCAN = "scan"


class ShoppingStatus(StrEnum):
    OPEN = "open"
    PURCHASED = "purchased"
    DISMISSED = "dismissed"


class StorageLocation(StrEnum):
    """Default locations plus household-defined location names.

    The four members below are seeded by default. Households can add custom
    locations; those values are created lazily as additional members so existing
    code can keep using ``StorageLocation`` uniformly.
    """

    FRIDGE = "fridge"
    FREEZER = "freezer"
    PANTRY = "pantry"
    COUNTER = "counter"

    @classmethod
    def _missing_(cls, value: object) -> "StorageLocation | None":
        if not isinstance(value, str):
            return None
        normalized = normalize_location_name(value)
        if not normalized:
            return None
        existing = cls._value2member_map_.get(normalized)
        if existing is not None:
            return existing
        member = str.__new__(cls, normalized)
        member._name_ = normalized.upper()
        member._value_ = normalized
        cls._value2member_map_[normalized] = member
        return member


class ScanStatus(StrEnum):
    AWAITING_UPLOAD = "AWAITING_UPLOAD"
    QUEUED = "QUEUED"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class InventoryItem(_EscenceModel):
    """Tracked inventory item persisted in Postgres."""

    id: str = Field(..., min_length=1, description="UUID primary key")
    label: str = Field(
        ...,
        min_length=1,
        description="Readable per-household ID for prompts, e.g. veg_tomato_01",
    )
    name: str = Field(..., min_length=1)
    category: str | None = Field(
        default=None, description="e.g. vegetable in V1; cosmetics, electronics, or book later"
    )
    storage_location: StorageLocation | None = Field(
        default=None, description="User-selected storage area: fridge, freezer, pantry, or counter"
    )
    position_note: str | None = Field(
        default=None, description="Descriptive position text reported by the model"
    )
    storage_tip: str | None = Field(
        default=None, description="Recommended storage, e.g. fridge, outside_dry, outside_wet"
    )
    quantity_note: str | None = None
    brand: str | None = None
    identified: bool = True
    amount_left: ItemAmountLeft = ItemAmountLeft.UNKNOWN
    expiry_source: ExpirySource | None = None
    status: ItemStatus = ItemStatus.PRESENT
    missed_scans: int = Field(default=0, ge=0)
    last_missed_at: datetime | None = None
    resolved_by: ResolvedBy | None = None
    pending_question: str | None = None
    last_seen_scan_id: str | None = None
    bought_at: date = Field(
        default_factory=today_utc, description="Date the expiry clock starts (defaults to today)"
    )
    expires_at: date | None = Field(
        default=None, description="Target expiry/use-by date (preset window or label date)"
    )
    resolved_at: date | None = Field(default=None, description="Date marked CONSUMED or WASTED")
    last_user_action_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)

    def to_prompt_dict(self) -> dict[str, str | int]:
        """Compact representation sent alongside a scan video (no DB timestamps)."""
        data: dict[str, str | int] = {
            "id": self.label,
            "label": self.label,
            "name": self.name,
            "status": self.status.value,
            "missed_scans": self.missed_scans,
        }
        if self.category:
            data["category"] = self.category
        if self.storage_location:
            data["storage_location"] = self.storage_location.value
        if self.position_note:
            data["position_note"] = self.position_note
        if self.quantity_note:
            data["quantity_note"] = self.quantity_note
        if self.brand:
            data["brand"] = self.brand
        if not self.identified:
            data["identified"] = False
        if self.amount_left is not ItemAmountLeft.UNKNOWN:
            data["amount_left"] = self.amount_left.value
        if self.expires_at:
            data["expires_at"] = self.expires_at.isoformat()
        return data


class ObservedItem(_EscenceModel):
    """Single item observation extracted by a model during a scan."""

    item_id: str | None = Field(
        default=None, description="Existing inventory ID if matched, otherwise None for a new item"
    )
    name: str = Field(..., min_length=1)
    brand: str | None = None
    category: str | None = None
    location: str | None = None
    quantity_note: str | None = None
    identified: bool = True
    amount_left: ItemAmountLeft = ItemAmountLeft.UNKNOWN
    seen: bool = True
    empty_spot: bool = False
    narrated_finished: bool = False
    observed_expires_at: date | None = Field(
        default=None, description="Visible use-by/sell-by date read from packaging, if any"
    )
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    notes: str | None = None

    @field_validator("brand", mode="before")
    @classmethod
    def _coerce_brand(cls, value: object) -> str | None:
        if value is None:
            return None
        if isinstance(value, str):
            cleaned = value.strip()
            return cleaned[:80] or None
        return None

    @field_validator("identified", mode="before")
    @classmethod
    def _coerce_identified(cls, value: object) -> bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in {"false", "no", "0", "unknown", "unclear"}:
                return False
            if normalized in {"true", "yes", "1", "clear"}:
                return True
        return True

    @field_validator("amount_left", mode="before")
    @classmethod
    def _coerce_amount_left(cls, value: object) -> ItemAmountLeft:
        if isinstance(value, ItemAmountLeft):
            return value
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in {member.value for member in ItemAmountLeft}:
                return ItemAmountLeft(normalized)
        return ItemAmountLeft.UNKNOWN


class ScanRequest(_EscenceModel):
    """Input passed to a provider adapter for a single video scan."""

    scan_id: str = Field(..., min_length=1)
    video_path: str = Field(..., min_length=1)
    location: StorageLocation
    tier: ScanTier = ScanTier.ROUTINE
    narration_notes: str | None = None
    inventory_items: list[InventoryItem] = Field(default_factory=list)


class ScanResult(_EscenceModel):
    """Normalized output returned by a provider adapter (and consumed by diff_engine)."""

    scan_id: str = Field(..., min_length=1)
    observations: list[ObservedItem] = Field(default_factory=list)
    transcript: str | None = None
    audio_available: bool = True
    warnings: list[str] = Field(default_factory=list)
    raw_response_path: str | None = None


class ScanRecord(_EscenceModel):
    """Metadata row stored in the scans table."""

    scan_id: str = Field(..., min_length=1)
    video_path: str = Field(..., min_length=1)
    raw_response_path: str | None = None
    tier: ScanTier = ScanTier.ROUTINE
    location: StorageLocation | None = None
    provider: str | None = None
    note: str | None = None
    status: ScanStatus = ScanStatus.PROCESSING
    transcript: str | None = None
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None
    video_deleted_at: datetime | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class Digest(_EscenceModel):
    """Daily summary of unseen, soon-to-expire, and auto-resolved items."""

    as_of: date
    horizon_days: int = Field(default=3, ge=0)
    unseen: list[InventoryItem] = Field(default_factory=list)
    expiring_soon: list[InventoryItem] = Field(default_factory=list)
    auto_resolved: list[InventoryItem] = Field(default_factory=list)
    questions: list[InventoryItem] = Field(default_factory=list)


class ShoppingListItem(_EscenceModel):
    """Shared household shopping-list entry."""

    id: str
    name: str
    normalized_name: str
    status: ShoppingStatus = ShoppingStatus.OPEN
    source_item_id: str | None = None
    last_outcome: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class MealDiet(StrEnum):
    ANY = "any"
    VEGETARIAN = "vegetarian"
    VEGAN = "vegan"
    MEDITERRANEAN = "mediterranean"
    HIGH_PROTEIN = "high_protein"
    LIGHT = "light"


class MealType(StrEnum):
    BREAKFAST = "breakfast"
    LUNCH = "lunch"
    DINNER = "dinner"


class MealPreferences(_EscenceModel):
    """Household-level recipe preferences."""

    diet: MealDiet = MealDiet.ANY
    cuisines: list[str] = Field(default_factory=list)
    meal_types: list[MealType] = Field(
        default_factory=lambda: [MealType.BREAKFAST, MealType.LUNCH, MealType.DINNER],
        min_length=1,
    )
    avoid_ingredients: list[str] = Field(default_factory=list)
    max_prep_minutes: int = Field(default=45, ge=5, le=180)

    @field_validator("cuisines", "avoid_ingredients", mode="before")
    @classmethod
    def _clean_string_list(cls, value: object) -> list[str]:
        if value is None:
            return []
        if isinstance(value, str):
            parts = value.split(",")
        elif isinstance(value, list):
            parts = [str(part) for part in value]
        else:
            return []
        cleaned: list[str] = []
        for part in parts:
            text = " ".join(part.strip().lower().split())
            if text and text not in cleaned:
                cleaned.append(text)
        return cleaned


class MealIdeaUse(_EscenceModel):
    """An inventory item that a recipe idea would use."""

    ingredient: str
    item_id: str
    item_name: str
    days_until_expiry: int | None = None


class MealIdea(_EscenceModel):
    """A recipe suggestion grounded in the household's current kitchen."""

    recipe_id: str
    title: str
    description: str
    meal_types: list[MealType] = Field(default_factory=list)
    cuisines: list[str] = Field(default_factory=list)
    diet_tags: list[str] = Field(default_factory=list)
    prep_minutes: int
    uses: list[MealIdeaUse] = Field(default_factory=list)
    missing_ingredients: list[str] = Field(default_factory=list)
    steps: list[str] = Field(default_factory=list)


class UsageLog(_EscenceModel):
    """Per-run telemetry stored in usage_log (matches architecture.md core rules)."""

    id: str | None = None
    scan_id: str = Field(..., min_length=1)
    tier: ScanTier
    provider: str = Field(..., min_length=1)
    model: str = Field(..., min_length=1)
    latency_ms: int = Field(ge=0)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    reasoning_tokens: int = Field(default=0, ge=0)
    video_fps_effective: float | None = Field(default=None, gt=0)
    frames_processed: int | None = Field(default=None, ge=0)
    estimated_cost_usd: float | None = Field(default=None, ge=0)
    warnings: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utc_now)


class ScanArtifact(_EscenceModel):
    """Worker output persisted to private object storage for idempotent retries."""

    result: ScanResult
    usage: UsageLog
    raw_response: dict[str, Any] = Field(default_factory=dict)
