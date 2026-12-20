"""Optional API token auth for the AgentOps backend.

Local loopback serving stays open so the demo works with no extra setup.
When AGENTOPS_API_TOKEN is set, every /v1 route requires that bearer token.
Binding a non-loopback host without a token is refused unless
AGENTOPS_ALLOW_INSECURE=1.
"""

from __future__ import annotations

import hmac
import os
from typing import Iterable

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def api_token() -> str | None:
    value = os.environ.get("AGENTOPS_API_TOKEN")
    if value and value.strip():
        return value.strip()
    return None


def auth_headers() -> dict[str, str]:
    token = api_token()
    if not token:
        return {}
    return {"Authorization": f"Bearer {token}"}


def token_matches(provided: str | None, expected: str) -> bool:
    if not provided:
        return False
    return hmac.compare_digest(provided, expected)


def extract_bearer(header: str | None) -> str | None:
    if not header:
        return None
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "bearer" or not value.strip():
        return None
    return value.strip()


def is_loopback_host(host: str) -> bool:
    return host.strip().lower() in LOOPBACK_HOSTS


def allow_insecure_bind() -> bool:
    return os.environ.get("AGENTOPS_ALLOW_INSECURE", "").strip() in {"1", "true", "yes"}


def bind_requires_token(host: str) -> bool:
    return not is_loopback_host(host) and not allow_insecure_bind()


def public_paths() -> Iterable[str]:
    return ("/health", "/", "/static")
