"""Verified Grok model ids and prices from official docs.

Sources checked 18 December 2026:
- https://docs.grok.com/developers/models
- https://docs.grok.com/developers/models/grok-4.7
- https://docs.grok.com/developers/pricing
- https://docs.x.ai/docs/models (redirects to the Grok models page)

Prices are USD per 1 million tokens. Do not add a model here without checking
those pages again.
"""

from __future__ import annotations

from typing import Any

# Official REST examples currently use this host.
# https://docs.grok.com/developers/quickstart
# The TypeScript SDK default is https://api.x.ai/v1. Both hosts answered
# unauthenticated /v1/models with HTTP 401 on 18 December 2026.
DEFAULT_BASE_URL = "https://api.grok.com/v1"
ALT_BASE_URL = "https://api.x.ai/v1"

DEFAULT_MODEL = "grok-4.7"

# Long-context rates apply once a request prompt reaches this many tokens.
LONG_CONTEXT_THRESHOLD = 200_000

# Verified 18 December 2026 against official pricing pages.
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
