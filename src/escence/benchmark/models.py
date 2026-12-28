"""Data models for repeatable provider benchmarks."""

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field

from escence.config import TierConfig
from escence.schemas import ScanTier


class TokenPricing(BaseModel):
    """Per-million-token prices used to estimate benchmark cost."""

    input_per_million_usd: float = Field(ge=0)
    output_per_million_usd: float = Field(ge=0)
    reasoning_per_million_usd: float | None = Field(default=None, ge=0)


def estimate_cost(
    input_tokens: int,
    output_tokens: int,
    reasoning_tokens: int,
    pricing: TokenPricing | None,
) -> float | None:
    """Estimate run cost when pricing is available."""
    if pricing is None:
        return None
    reasoning_rate = (
        pricing.reasoning_per_million_usd
        if pricing.reasoning_per_million_usd is not None
        else pricing.output_per_million_usd
    )
    total = (
        input_tokens * pricing.input_per_million_usd
        + output_tokens * pricing.output_per_million_usd
        + reasoning_tokens * reasoning_rate
    ) / 1_000_000
    return round(total, 8)


class BenchmarkTarget(BaseModel):
    """One provider/tier/video_fps configuration to benchmark."""

    provider: str = Field(..., min_length=1)
    tier: ScanTier
    tier_config: TierConfig


class BenchmarkProgress(BaseModel):
    """Progress event emitted around each benchmark run."""

    current: int = Field(ge=1)
    total: int = Field(ge=1)
    video: str
    provider: str
    model: str
    tier: ScanTier
    requested_video_fps: Literal["auto"] | float
    repeat_index: int = Field(default=1, ge=1)
    status: Literal["started", "ok", "error"]
    latency_ms: int | None = Field(default=None, ge=0)
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    reasoning_tokens: int | None = Field(default=None, ge=0)
    observations_count: int | None = Field(default=None, ge=0)
    error: str | None = None


class BenchmarkRunResult(BaseModel):
    """Telemetry and outcome for one benchmark scan."""

    video: str
    provider: str
    model: str
    tier: ScanTier
    requested_video_fps: Literal["auto"] | float
    repeat_index: int = Field(default=1, ge=1)
    status: Literal["ok", "error"] = "ok"
    latency_ms: int = Field(default=0, ge=0)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    reasoning_tokens: int = Field(default=0, ge=0)
    estimated_cost_usd: float | None = Field(default=None, ge=0)
    observations_count: int = Field(default=0, ge=0)
    warnings: list[str] = Field(default_factory=list)
    error: str | None = None
    raw_response_path: str | None = None


class BenchmarkReport(BaseModel):
    """Complete benchmark artifact written as JSON and Markdown."""

    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    note: str | None = None
    videos: list[str] = Field(default_factory=list)
    runs: list[BenchmarkRunResult] = Field(default_factory=list)
