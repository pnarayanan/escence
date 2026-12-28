"""Provider adapter registry and tier config resolution."""

from escence.adapters.base import ScanAdapter
from escence.adapters.gemini import GeminiAdapter
from escence.adapters.glimpse import GlimpseAdapter
from escence.config import TierConfig
from escence.schemas import ScanTier


def resolve_tier_config(
    tiers: dict[ScanTier, TierConfig],
    fallbacks: dict[str, TierConfig],
    tier: ScanTier,
    provider_override: str | None = None,
) -> TierConfig:
    """Resolve a tier config, using fallback provider entries when requested."""
    if provider_override is None:
        return tiers[tier]
    tier_cfg = tiers[tier]
    if tier_cfg.provider == provider_override:
        return tier_cfg
    fallback_key = f"{provider_override}_{tier.value}"
    if fallback_key in fallbacks:
        return fallbacks[fallback_key]
    raise ValueError(
        f"No config found for provider '{provider_override}' and tier '{tier.value}' "
        f"(expected 'fallbacks.{fallback_key}' in config.yaml)."
    )


def build_adapter(provider: str) -> ScanAdapter:
    """Construct the configured adapter for a provider name."""
    if provider == "gemini":
        return GeminiAdapter()
    if provider == "glimpse":
        return GlimpseAdapter()
    raise ValueError(f"Unsupported provider '{provider}'. Expected 'gemini' or 'glimpse'.")


def available_providers(
    tiers: dict[ScanTier, TierConfig],
    fallbacks: dict[str, TierConfig],
) -> list[str]:
    """Return providers referenced by configured tiers and fallbacks, in order."""
    providers: list[str] = []
    for tier_cfg in [*tiers.values(), *fallbacks.values()]:
        if tier_cfg.provider not in providers:
            providers.append(tier_cfg.provider)
    return providers
