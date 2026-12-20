"""Read Grok credentials from the environment. Keys are never hardcoded."""

from __future__ import annotations

import os
from contextlib import contextmanager
from typing import Iterator

from agentops.errors import MissingCredentialsError

# Official TypeScript SDK docs: XAI_API_KEY takes precedence when both are set.
# https://docs.grok.com/developers/sdk/typescript/configuration
KEY_ENV_VARS = ("XAI_API_KEY", "GROK_API_KEY")


def get_api_key() -> str | None:
    """Return the first non-empty Grok key from the environment, or None."""
    for name in KEY_ENV_VARS:
        value = os.environ.get(name)
        if value and value.strip():
            return value.strip()
    return None


def require_api_key() -> str:
    """Return a Grok API key or raise MissingCredentialsError."""
    key = get_api_key()
    if key is None:
        raise MissingCredentialsError(
            "Missing Grok API key. Set GROK_API_KEY or XAI_API_KEY in the environment. "
            "The local demo still runs without a key: agentops demo"
        )
    return key


def credentials_available() -> bool:
    return get_api_key() is not None


@contextmanager
def without_api_keys() -> Iterator[None]:
    """Temporarily hide Grok keys so a missing-key stress run is a real failure."""
    saved = {name: os.environ.pop(name) for name in KEY_ENV_VARS if name in os.environ}
    try:
        yield
    finally:
        os.environ.update(saved)
