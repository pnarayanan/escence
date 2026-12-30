"""Configuration and .env loader for Escence."""

import os
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

from escence.schemas import ScanTier


class StorageConfig(BaseModel):
    """Local paths for saved scan artifacts."""

    scans_dir: Path = Path("data/scans")
    uploads_dir: Path = Path("data/uploads")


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
    scanning_enabled: bool = True


class AppConfig(BaseModel):
    """Top-level configuration loaded from config.yaml."""

    storage: StorageConfig = Field(default_factory=StorageConfig)
    tiers: dict[ScanTier, TierConfig]
    fallbacks: dict[str, TierConfig] = Field(default_factory=dict)
    api: ApiConfig = Field(default_factory=ApiConfig)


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
    if scans_override or uploads_override:
        updates: dict[str, Path] = {}
        if scans_override:
            updates["scans_dir"] = Path(scans_override)
        if uploads_override:
            updates["uploads_dir"] = Path(uploads_override)
        cfg = cfg.model_copy(update={"storage": cfg.storage.model_copy(update=updates)})

    scanning_override = os.environ.get("ESCENCE_SCANNING_ENABLED")
    if scanning_override is not None:
        enabled = scanning_override.strip().lower() not in {"0", "false", "no", "off"}
        cfg = cfg.model_copy(
            update={"api": cfg.api.model_copy(update={"scanning_enabled": enabled})}
        )

    return cfg
