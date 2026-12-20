"""Trace and span records produced by real executions."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id() -> str:
    return uuid4().hex


@dataclass
class Span:
    id: str
    trace_id: str
    parent_id: str | None
    name: str
    kind: str
    started_at: str
    ended_at: str | None = None
    status: str = "running"
    input: Any = None
    output: Any = None
    error: dict[str, Any] | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "trace_id": self.trace_id,
            "parent_id": self.parent_id,
            "name": self.name,
            "kind": self.kind,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "status": self.status,
            "input": self.input,
            "output": self.output,
            "error": self.error,
            "metadata": self.metadata,
        }


@dataclass
class Trace:
    id: str
    name: str
    started_at: str
    ended_at: str | None = None
    status: str = "running"
    input: Any = None
    output: Any = None
    error: dict[str, Any] | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    spans: list[Span] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "status": self.status,
            "input": self.input,
            "output": self.output,
            "error": self.error,
            "metadata": self.metadata,
            "spans": [span.to_dict() for span in self.spans],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Trace:
        spans = [
            Span(
                id=item["id"],
                trace_id=item["trace_id"],
                parent_id=item.get("parent_id"),
                name=item["name"],
                kind=item.get("kind", "span"),
                started_at=item["started_at"],
                ended_at=item.get("ended_at"),
                status=item.get("status", "ok"),
                input=item.get("input"),
                output=item.get("output"),
                error=item.get("error"),
                metadata=item.get("metadata") or {},
            )
            for item in data.get("spans") or []
        ]
        return cls(
            id=data["id"],
            name=data["name"],
            started_at=data["started_at"],
            ended_at=data.get("ended_at"),
            status=data.get("status", "ok"),
            input=data.get("input"),
            output=data.get("output"),
            error=data.get("error"),
            metadata=data.get("metadata") or {},
            spans=spans,
        )
