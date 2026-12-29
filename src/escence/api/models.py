"""Request and response models for the Escence HTTP API."""

from datetime import date

from pydantic import BaseModel, Field

from escence.schemas import (
    InventoryItem,
    ItemStatus,
    ObservedItem,
    ScanStatus,
    ScanTier,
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
    video_path: str
    raw_response_path: str
    latency_ms: int = Field(ge=0)
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    reasoning_tokens: int = Field(ge=0)
    transcript: str | None = None
    warnings: list[str] = Field(default_factory=list)
    observations: list[ObservedItem] = Field(default_factory=list)
    items: list[InventoryItem] = Field(default_factory=list)


class ResolveRequest(BaseModel):
    """Explicit user resolution for an inventory item."""

    status: ItemStatus
    resolved_at: date | None = None
