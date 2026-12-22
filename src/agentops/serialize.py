"""JSON-safe conversion for span inputs, outputs, and errors."""

from __future__ import annotations

import traceback
from typing import Any

MAX_DEPTH = 8
MAX_STRING = 8_192
MAX_ITEMS = 100
MAX_TRACEBACK = 8_192


def to_jsonable(value: Any, *, depth: int = 0) -> Any:
    if depth > MAX_DEPTH:
        return _truncate_text(repr(value))
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        if value != value or value in {float("inf"), float("-inf")}:
            return str(value)
        return value
    if isinstance(value, str):
        return _truncate_text(value)
    if isinstance(value, bytes):
        return _truncate_text(value.decode("utf-8", errors="replace"))
    if isinstance(value, dict):
        items = list(value.items())
        converted = {str(k): to_jsonable(v, depth=depth + 1) for k, v in items[:MAX_ITEMS]}
        if len(items) > MAX_ITEMS:
            converted["__truncated__"] = f"{len(items) - MAX_ITEMS} more keys omitted"
        return converted
    if isinstance(value, (list, tuple)):
        converted = [to_jsonable(v, depth=depth + 1) for v in value[:MAX_ITEMS]]
        if len(value) > MAX_ITEMS:
            converted.append(f"... {len(value) - MAX_ITEMS} more items omitted")
        return converted
    if isinstance(value, set):
        return to_jsonable(list(value), depth=depth)
    if hasattr(value, "model_dump"):
        try:
            return to_jsonable(value.model_dump(), depth=depth + 1)
        except Exception:
            return _truncate_text(repr(value))
    return _truncate_text(repr(value))


def error_payload(exc: BaseException) -> dict[str, Any]:
    tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    return {
        "type": type(exc).__name__,
        "message": _truncate_text(str(exc)),
        "traceback": _truncate_text(tb, limit=MAX_TRACEBACK),
    }


def _truncate_text(value: str, *, limit: int = MAX_STRING) -> str:
    if len(value) <= limit:
        return value
    omitted = len(value) - limit
    return f"{value[:limit]}... [{omitted} chars truncated]"
