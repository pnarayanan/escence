"""Data models for repeatable provider benchmarks."""

from datetime import UTC, datetime
from typing import Literal

from pydantic import BaseModel, Field

from escence.config import TierConfig
from escence.pricing import TokenPricing as TokenPricing
from escence.pricing import estimate_cost as estimate_cost
from escence.schemas import ScanTier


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
