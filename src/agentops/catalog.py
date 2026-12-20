"""Verified Grok model ids and prices from official docs.

Sources checked 20 December 2026:
- https://docs.grok.com/developers/models
- https://docs.grok.com/developers/models/grok-4.7
- https://docs.grok.com/developers/pricing
- https://docs.grok.com/developers/rest-api-reference/inference
- https://docs.grok.com/developers/cost-tracking

Prices are USD per 1 million tokens. Do not add a model here without checking
those pages again.
"""

from __future__ import annotations

from typing import Any

# Official inference base URL as of 20 December 2026:
# https://docs.grok.com/developers/rest-api-reference/inference
# REST examples use https://api.grok.com/v1.
# https://api.x.ai/v1 remains a compatibility host and still answers.
DEFAULT_BASE_URL = "https://api.grok.com/v1"
ALT_BASE_URL = "https://api.x.ai/v1"

DEFAULT_MODEL = "grok-4.7"

# Long-context rates apply once a request prompt reaches this many tokens.
# Official pricing: all tokens in the request are billed at long-context rates.
LONG_CONTEXT_THRESHOLD = 200_000

# 1 USD = 10^10 ticks. https://docs.grok.com/developers/cost-tracking
USD_TICKS = 10_000_000_000

# Verified 20 December 2026 against official pricing pages.
MODELS: dict[str, dict[str, Any]] = {
    "grok-4.7": {
        "id": "grok-4.7",
        "aliases": ["grok-4.7-latest"],
        "context_tokens": 500_000,
        "input_per_million": 2.00,
        "cached_input_per_million": 0.50,
        "output_per_million": 6.00,
        "long_input_per_million": 4.00,
        "long_cached_input_per_million": 1.00,
        "long_output_per_million": 12.00,
        "long_context_threshold": LONG_CONTEXT_THRESHOLD,
    },
    "grok-4.6": {
        "id": "grok-4.6",
        "aliases": ["grok-4.6-latest"],
        "context_tokens": 500_000,
        "input_per_million": 2.00,
        "cached_input_per_million": 0.50,
        "output_per_million": 6.00,
        "long_input_per_million": 4.00,
        "long_cached_input_per_million": 1.00,
        "long_output_per_million": 12.00,
        "long_context_threshold": LONG_CONTEXT_THRESHOLD,
    },
    "grok-4.5": {
        "id": "grok-4.5",
        "aliases": ["grok-4.5-latest"],
        "context_tokens": 500_000,
        "input_per_million": 2.00,
        "cached_input_per_million": 0.30,
        "output_per_million": 6.00,
        "long_input_per_million": 4.00,
        "long_cached_input_per_million": 0.60,
        "long_output_per_million": 12.00,
        "long_context_threshold": LONG_CONTEXT_THRESHOLD,
    },
    "grok-4.3": {
        "id": "grok-4.3",
        "aliases": ["grok-4.3-latest"],
        "context_tokens": 1_000_000,
        "input_per_million": 1.25,
        "cached_input_per_million": 0.20,
        "output_per_million": 2.50,
        "long_input_per_million": 2.50,
        "long_cached_input_per_million": 0.40,
        "long_output_per_million": 5.00,
        "long_context_threshold": LONG_CONTEXT_THRESHOLD,
    },
}


def resolve_model(model: str) -> dict[str, Any] | None:
    """Return the catalog entry for a model id or alias, or None if unknown."""
    if model in MODELS:
        return MODELS[model]
    for entry in MODELS.values():
        if model in entry["aliases"]:
            return entry
    return None


def estimate_cost_usd(
    model: str,
    *,
    input_tokens: int,
    output_tokens: int,
    cached_tokens: int = 0,
) -> float | None:
    """Estimate request cost from verified list prices. Unknown models return None."""
    entry = resolve_model(model)
    if entry is None:
        return None
    cached = max(cached_tokens, 0)
    uncached = max(input_tokens - cached, 0)
    long_context = input_tokens >= int(entry["long_context_threshold"])
    if long_context:
        input_rate = float(entry["long_input_per_million"])
        cached_rate = float(entry["long_cached_input_per_million"])
        output_rate = float(entry["long_output_per_million"])
    else:
        input_rate = float(entry["input_per_million"])
        cached_rate = float(entry["cached_input_per_million"])
        output_rate = float(entry["output_per_million"])
    cost = (
        uncached * input_rate
        + cached * cached_rate
        + max(output_tokens, 0) * output_rate
    ) / 1_000_000
    return round(cost, 10)


def provider_cost_usd(usage: dict[str, Any] | None) -> float | None:
    """Convert provider-reported cost_in_usd_ticks to USD. Missing values return None."""
    if not usage:
        return None
    ticks = usage.get("cost_in_usd_ticks")
    if ticks is None:
        return None
    try:
        value = int(ticks)
    except (TypeError, ValueError):
        return None
    if value < 0:
        return None
    return round(value / USD_TICKS, 10)


def cost_breakdown(
    model: str,
    usage: dict[str, Any] | None,
) -> dict[str, Any]:
    """Return estimated and provider-reported costs without mixing the two."""
    usage = usage or {}
    input_tokens = int(usage.get("input_tokens") or usage.get("prompt_tokens") or 0)
    output_tokens = int(usage.get("output_tokens") or usage.get("completion_tokens") or 0)
    cached_tokens = int(
        (usage.get("input_tokens_details") or {}).get("cached_tokens")
        or (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
        or usage.get("cached_tokens")
        or 0
    )
    estimated = None
    if usage:
        estimated = estimate_cost_usd(
            model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cached_tokens=cached_tokens,
        )
    reported = provider_cost_usd(usage)
    source = "provider" if reported is not None else ("estimate" if estimated is not None else None)
    return {
        "estimated_cost_usd": estimated,
        "provider_cost_usd": reported,
        "cost_usd": reported if reported is not None else estimated,
        "cost_source": source,
        "input_tokens": input_tokens if usage else None,
        "output_tokens": output_tokens if usage else None,
        "cached_tokens": cached_tokens if usage else None,
    }
