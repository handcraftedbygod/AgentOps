"""JSON-safe conversion for span inputs, outputs, and errors."""

from __future__ import annotations

import traceback
from typing import Any


def to_jsonable(value: Any, *, depth: int = 0) -> Any:
    if depth > 8:
        return repr(value)
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, dict):
        return {str(k): to_jsonable(v, depth=depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_jsonable(v, depth=depth + 1) for v in value]
    if isinstance(value, set):
        return [to_jsonable(v, depth=depth + 1) for v in value]
    if hasattr(value, "model_dump"):
        try:
            return to_jsonable(value.model_dump(), depth=depth + 1)
        except Exception:
            return repr(value)
    return repr(value)


def error_payload(exc: BaseException) -> dict[str, Any]:
    return {
        "type": type(exc).__name__,
        "message": str(exc),
        "traceback": "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)),
    }
