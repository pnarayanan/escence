"""Configuration and .env loader for Escence."""

import os
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

from escence.pricing import TokenPricing
from escence.schemas import ScanTier


class StorageConfig(BaseModel):
    """Where scan artifacts live: local filesystem or private Cloudflare R2."""

    backend: Literal["local", "r2"] = "local"
    scans_dir: Path = Path("data/scans")
    uploads_dir: Path = Path("data/uploads")
    upload_url_ttl_seconds: int = Field(default=900, gt=0)
    download_url_ttl_seconds: int = Field(default=300, gt=0)


class WorkerConfig(BaseModel):
    """Background scan worker polling, leasing, and retry settings."""

    poll_interval_seconds: float = Field(default=2.0, gt=0)
    lease_seconds: int = Field(default=180, gt=0)
    max_attempts: int = Field(default=3, gt=0)
    retry_base_seconds: float = Field(default=30.0, ge=0)


class TierConfig(BaseModel):
    """Model routing settings for one scan tier."""

    provider: str = Field(..., min_length=1)
    model: str = Field(..., min_length=1)
    video_fps: Literal["auto"] | float = "auto"
    allow_web_search: bool = False
    base_url: str | None = None
    reasoning_effort: str | None = None


class ApiConfig(BaseModel):
    """Server-enforced API limits and allowed model choices."""

    allowed_providers: list[str] = Field(default_factory=lambda: ["gemini", "glimpse"])
    allowed_tiers: list[ScanTier] = Field(default_factory=lambda: list(ScanTier))
    max_upload_bytes: int = Field(default=75 * 1024 * 1024, gt=0)
    daily_scan_limit: int = Field(default=10, gt=0)
    global_daily_scan_limit: int = Field(default=100, gt=0)
    global_daily_spend_cap_usd: float | None = Field(default=10.0, gt=0)
    scanning_enabled: bool = True


class RetentionConfig(BaseModel):
    """Automatic retention policy for uploaded scan videos."""

    video_days: int = Field(default=30, ge=1)
    cleanup_interval_seconds: float = Field(default=3600.0, gt=0)


class AppConfig(BaseModel):
    """Top-level configuration loaded from config.yaml."""

    storage: StorageConfig = Field(default_factory=StorageConfig)
    tiers: dict[ScanTier, TierConfig]
    fallbacks: dict[str, TierConfig] = Field(default_factory=dict)
    api: ApiConfig = Field(default_factory=ApiConfig)
    worker: WorkerConfig = Field(default_factory=WorkerConfig)
    retention: RetentionConfig = Field(default_factory=RetentionConfig)
    pricing: dict[str, TokenPricing] = Field(default_factory=dict)


def load_dotenv(env_path: str | Path = ".env") -> None:
    """Populate unset environment variables from a simple KEY=VALUE .env file."""
    path = Path(env_path)
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, value)


def load_config(config_path: str | Path | None = None) -> AppConfig:
    """Load config.yaml and apply optional ESCENCE_* environment overrides."""
    raw_path = config_path or os.environ.get("ESCENCE_CONFIG_PATH") or "config.yaml"
    data = yaml.safe_load(Path(raw_path).read_text(encoding="utf-8")) or {}
    cfg = AppConfig.model_validate(data)

    scans_override = os.environ.get("ESCENCE_SCANS_DIR")
    uploads_override = os.environ.get("ESCENCE_UPLOADS_DIR")
    backend_override = os.environ.get("ESCENCE_STORAGE_BACKEND")
    storage_updates: dict[str, object] = {}
    if scans_override:
        storage_updates["scans_dir"] = Path(scans_override)
    if uploads_override:
        storage_updates["uploads_dir"] = Path(uploads_override)
    if backend_override:
        backend = backend_override.strip().lower()
        if backend not in {"local", "r2"}:
            raise ValueError("ESCENCE_STORAGE_BACKEND must be 'local' or 'r2'")
        storage_updates["backend"] = backend
    if storage_updates:
        cfg = cfg.model_copy(update={"storage": cfg.storage.model_copy(update=storage_updates)})

    scanning_override = os.environ.get("ESCENCE_SCANNING_ENABLED")
    if scanning_override is not None:
        enabled = scanning_override.strip().lower() not in {"0", "false", "no", "off"}
        cfg = cfg.model_copy(
            update={"api": cfg.api.model_copy(update={"scanning_enabled": enabled})}
        )

    retention_override = os.environ.get("ESCENCE_VIDEO_RETENTION_DAYS")
    if retention_override is not None:
        cfg = cfg.model_copy(
            update={
                "retention": cfg.retention.model_copy(
                    update={"video_days": int(retention_override)}
                )
            }
        )

    return cfg
