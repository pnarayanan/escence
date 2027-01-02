"""Request and response models for the Escence HTTP API."""

from datetime import date, datetime

from pydantic import BaseModel, Field

from escence.schemas import (
    InventoryItem,
    ItemStatus,
    ObservedItem,
    ScanStatus,
    ScanTier,
    ShoppingStatus,
    StorageKind,
    StorageLocation,
)


class ScanResponse(BaseModel):
    """Result of a completed video scan submitted through the API."""

    scan_id: str
    status: ScanStatus
    tier: ScanTier
    location: StorageLocation | None = None
    provider: str
    model: str
    video_name: str | None = None
    latency_ms: int = Field(ge=0)
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    reasoning_tokens: int = Field(ge=0)
    transcript: str | None = None
    warnings: list[str] = Field(default_factory=list)
    observations: list[ObservedItem] = Field(default_factory=list)
    items: list[InventoryItem] = Field(default_factory=list)


class ScanSummary(BaseModel):
    """Safe scan metadata for history listings."""

    scan_id: str
    status: ScanStatus
    tier: ScanTier
    location: StorageLocation | None = None
    video_name: str | None = None
    video_available: bool = True
    transcript: str | None = None
    warnings: list[str] = Field(default_factory=list)
    error_code: str | None = None
    created_at: datetime
    updated_at: datetime


class ScanDetailResponse(ScanSummary):
    """Single scan status plus observations when the worker has finished."""

    observations: list[ObservedItem] = Field(default_factory=list)


class ScanUploadResponse(BaseModel):
    """Queued scan plus short-lived direct upload target."""

    scan_id: str
    status: ScanStatus
    location: StorageLocation | None = None
    upload_url: str
    upload_method: str = "PUT"
    upload_headers: dict[str, str] = Field(default_factory=dict)
    expires_in_seconds: int = Field(ge=1)


class ResolveRequest(BaseModel):
    """Explicit user resolution for an inventory item."""

    status: ItemStatus
    resolved_at: date | None = None


class InviteRequest(BaseModel):
    """Owner request to invite someone into the current household."""

    email: str = Field(..., min_length=3)


class InviteResponse(BaseModel):
    """Shareable invite once created."""

    email: str
    invite_url: str
    expires_in_days: int = 7


class CurrentContextResponse(BaseModel):
    """Verified current session context."""

    user_id: str
    household_id: str
    household_name: str = "Household"
    role: str | None = None
    timezone: str = "UTC"
    scan_mode: str = "sync"


class LocationCreateRequest(BaseModel):
    """Household-defined storage location request."""

    name: str = Field(..., min_length=1, max_length=60)
    kind: StorageKind = StorageKind.PANTRY


class LocationResponse(BaseModel):
    """Configured storage location for the current household."""

    name: str
    kind: StorageKind = StorageKind.PANTRY


class HouseholdNameRequest(BaseModel):
    """Rename the current household."""

    name: str = Field(..., min_length=1, max_length=60)


class HouseholdNameResponse(BaseModel):
    """Current household display name."""

    name: str


class HouseholdTimezoneRequest(BaseModel):
    """Set or auto-detect the household timezone."""

    timezone: str = Field(..., min_length=1, max_length=64)
    auto: bool = False


class HouseholdTimezoneResponse(BaseModel):
    """Current household timezone."""

    timezone: str


class ShoppingItemCreateRequest(BaseModel):
    """Manual shopping-list entry."""

    name: str = Field(..., min_length=1, max_length=80)


class ShoppingItemUpdateRequest(BaseModel):
    """Mark a shopping entry purchased or dismissed."""

    status: ShoppingStatus


class NativeGoogleAuthRequest(BaseModel):
    """Native iOS Google sign-in: verified ID token plus optional invite."""

    id_token: str = Field(..., min_length=20)
    nonce: str = Field(..., min_length=8, max_length=256)
    invite_token: str | None = None
    terms_accepted: bool = False


class NativeAppleAuthRequest(BaseModel):
    """Native iOS Apple sign-in: verified identity token plus optional invite."""

    identity_token: str = Field(..., min_length=20)
    nonce: str = Field(..., min_length=16, max_length=256)
    name: str | None = Field(default=None, max_length=120)
    invite_token: str | None = None
    terms_accepted: bool = False


class NativeAuthResponse(BaseModel):
    """Bearer session returned to the native client after sign-in."""

    token: str
    token_type: str = "bearer"
    user_id: str
    household_id: str
    household_name: str = "Household"
    role: str | None = None
    timezone: str = "UTC"
    scan_mode: str = "sync"
    expires_in_days: int
