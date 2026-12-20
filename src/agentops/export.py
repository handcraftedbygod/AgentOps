"""Exporters that persist finished traces from real executions."""

from __future__ import annotations

from typing import Any, Protocol

import httpx

from agentops.auth import auth_headers
from agentops.errors import TraceExportError
from agentops.records import Trace


class Exporter(Protocol):
    def export(self, trace: Trace) -> None: ...


class MemoryExporter:
    """Keep traces in process memory. Used by tests."""

    def __init__(self) -> None:
        self.traces: dict[str, Trace] = {}

    def export(self, trace: Trace) -> None:
        self.traces[trace.id] = trace

    def get(self, trace_id: str) -> Trace | None:
        return self.traces.get(trace_id)


class HttpExporter:
    """POST finished traces to the FastAPI backend."""

    def __init__(self, endpoint: str, *, timeout: float = 10.0) -> None:
        self.endpoint = endpoint.rstrip("/")
        self.timeout = timeout

    def export(self, trace: Trace) -> None:
        url = f"{self.endpoint}/v1/traces"
        try:
            response = httpx.post(
                url,
                json=trace.to_dict(),
                headers=auth_headers(),
                timeout=self.timeout,
            )
        except httpx.HTTPError as exc:
            raise TraceExportError(f"Could not reach AgentOps backend at {url}: {exc}") from exc
        if response.status_code >= 400:
            raise TraceExportError(
                f"Backend rejected trace {trace.id}: HTTP {response.status_code} {response.text}"
            )


class StoreExporter:
    """Write finished traces straight into the local SQLite store."""

    def __init__(self, store: Any) -> None:
        self.store = store

    def export(self, trace: Trace) -> None:
        self.store.put_trace(trace.to_dict())


class CompositeExporter:
    def __init__(self, *exporters: Exporter) -> None:
        self.exporters = exporters

    def export(self, trace: Trace) -> None:
        errors: list[str] = []
        for exporter in self.exporters:
            try:
                exporter.export(trace)
            except TraceExportError as exc:
                errors.append(str(exc))
        if errors:
            raise TraceExportError("; ".join(errors))
