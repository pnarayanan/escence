"""Token pricing helpers shared by benchmarks and live usage records."""

from collections.abc import Mapping

from pydantic import BaseModel, Field

from escence.schemas import UsageLog


class TokenPricing(BaseModel):
    """Per-million-token prices used to estimate model cost."""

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


def lookup_pricing(
    pricing: Mapping[str, TokenPricing] | None,
    provider: str,
    model: str,
) -> TokenPricing | None:
    """Find pricing by 'provider/model' first, then model name."""
    if not pricing:
        return None
    return pricing.get(f"{provider}/{model}") or pricing.get(model)


def apply_usage_cost(
    usage: UsageLog,
    pricing: Mapping[str, TokenPricing] | None,
) -> UsageLog:
    """Return usage with estimated_cost_usd filled when pricing is configured."""
    entry = lookup_pricing(pricing, usage.provider, usage.model)
    cost = estimate_cost(
        usage.input_tokens,
        usage.output_tokens,
        usage.reasoning_tokens,
        entry,
    )
    if cost is None:
        return usage
    return usage.model_copy(update={"estimated_cost_usd": cost})
