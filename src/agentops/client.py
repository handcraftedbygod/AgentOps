"""First-class Python SDK: traces, nested spans, tools, errors, metadata."""

from __future__ import annotations

import functools
import inspect
import os
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Callable, Iterator, TypeVar

from agentops.errors import TraceExportError
from agentops.export import CompositeExporter, Exporter, HttpExporter, MemoryExporter
from agentops.records import Span, Trace, new_id, utc_now
from agentops.serialize import error_payload, to_jsonable

F = TypeVar("F", bound=Callable[..., Any])

_current_client: ContextVar[AgentOps | None] = ContextVar("agentops_client", default=None)
_current_trace: ContextVar[Trace | None] = ContextVar("agentops_trace", default=None)
_current_span: ContextVar[Span | None] = ContextVar("agentops_span", default=None)

DEFAULT_ENDPOINT = "http://127.0.0.1:8765"


class AgentOps:
    """Trace real function executions and export the finished trace."""

    def __init__(
        self,
        endpoint: str | None = None,
        *,
        exporter: Exporter | None = None,
        export: bool = True,
        default_metadata: dict[str, Any] | None = None,
    ) -> None:
        self.endpoint = (endpoint or os.environ.get("AGENTOPS_ENDPOINT") or DEFAULT_ENDPOINT).rstrip("/")
        self.export_enabled = export
        self.default_metadata = dict(default_metadata or {})
        self.memory = MemoryExporter()
        if exporter is not None:
            self.exporter: Exporter = exporter
        elif export:
            self.exporter = CompositeExporter(self.memory, HttpExporter(self.endpoint))
        else:
            self.exporter = self.memory
        self.last_trace: Trace | None = None
        self.last_export_error: str | None = None

    def trace(
        self,
        _fn: F | None = None,
        *,
        name: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> F | Callable[[F], F]:
        """Decorate a function so each call becomes a trace, or a nested span if one is active."""

        def decorator(fn: F) -> F:
            @functools.wraps(fn)
            def wrapper(*args: Any, **kwargs: Any) -> Any:
                span_name = name or fn.__name__
                call_input = _call_input(fn, args, kwargs)
                if _current_trace.get() is not None:
                    with self.span(span_name, kind="function", metadata=metadata, input=call_input) as span:
                        result = fn(*args, **kwargs)
                        span.output = to_jsonable(result)
                        return result
                with self.start_trace(span_name, metadata=metadata, input=call_input) as trace:
                    result = fn(*args, **kwargs)
                    trace.output = to_jsonable(result)
                    root = _current_span.get()
                    if root is not None:
                        root.output = trace.output
                    return result

            return wrapper  # type: ignore[return-value]

        if _fn is not None:
            return decorator(_fn)
        return decorator

    def tool(
        self,
        _fn: F | None = None,
        *,
        name: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> F | Callable[[F], F]:
        """Decorate a tool function so each call is recorded as a tool span."""

        def decorator(fn: F) -> F:
            @functools.wraps(fn)
            def wrapper(*args: Any, **kwargs: Any) -> Any:
                span_name = name or fn.__name__
                call_input = _call_input(fn, args, kwargs)
                started_here = False
                if _current_trace.get() is None:
                    started_here = True
                    self._begin_trace(span_name, metadata=metadata, input=call_input)
                try:
                    with self.span(span_name, kind="tool", metadata=metadata, input=call_input) as span:
                        result = fn(*args, **kwargs)
                        span.output = to_jsonable(result)
                        return result
                finally:
                    if started_here:
                        self._finish_trace()

            return wrapper  # type: ignore[return-value]

        if _fn is not None:
            return decorator(_fn)
        return decorator

    @contextmanager
    def start_trace(
        self,
        name: str,
        *,
        metadata: dict[str, Any] | None = None,
        input: Any = None,
    ) -> Iterator[Trace]:
        self._begin_trace(name, metadata=metadata, input=input)
        try:
            yield _current_trace.get()  # type: ignore[misc]
        except Exception as exc:
            self._record_error(exc)
            raise
        finally:
            self._finish_trace()

    @contextmanager
    def span(
        self,
        name: str,
        *,
        kind: str = "span",
        metadata: dict[str, Any] | None = None,
        input: Any = None,
    ) -> Iterator[Span]:
        trace = _current_trace.get()
        if trace is None:
            raise RuntimeError("ops.span() requires an active trace. Call it inside @ops.trace or ops.start_trace().")
        parent = _current_span.get()
        span = Span(
            id=new_id(),
            trace_id=trace.id,
            parent_id=parent.id if parent is not None else None,
            name=name,
            kind=kind,
            started_at=utc_now(),
            input=to_jsonable(input) if input is not None else None,
            metadata=dict(metadata or {}),
        )
        trace.spans.append(span)
        token = _current_span.set(span)
        client_token = _current_client.set(self)
        try:
            yield span
            if span.status == "running":
                span.status = "ok"
        except Exception as exc:
            span.status = "error"
            span.error = error_payload(exc)
            raise
        finally:
            span.ended_at = utc_now()
            _current_span.reset(token)
            _current_client.reset(client_token)

    def set_metadata(self, **kwargs: Any) -> None:
        """Attach custom metadata to the active trace and current span."""
        trace = _current_trace.get()
        if trace is None:
            raise RuntimeError("ops.set_metadata() requires an active trace.")
        clean = {key: to_jsonable(value) for key, value in kwargs.items()}
        trace.metadata.update(clean)
        span = _current_span.get()
        if span is not None:
            span.metadata.update(clean)

    def current_trace_id(self) -> str | None:
        trace = _current_trace.get()
        return trace.id if trace is not None else None

    def current_trace(self) -> Trace | None:
        return _current_trace.get()

    def _begin_trace(
        self,
        name: str,
        *,
        metadata: dict[str, Any] | None = None,
        input: Any = None,
    ) -> Trace:
        if _current_trace.get() is not None:
            raise RuntimeError("A trace is already active on this context.")
        merged = dict(self.default_metadata)
        if metadata:
            merged.update(metadata)
        trace = Trace(
            id=new_id(),
            name=name,
            started_at=utc_now(),
            input=to_jsonable(input) if input is not None else None,
            metadata=merged,
        )
        root = Span(
            id=new_id(),
            trace_id=trace.id,
            parent_id=None,
            name=name,
            kind="trace",
            started_at=trace.started_at,
            input=trace.input,
            metadata=dict(merged),
        )
        trace.spans.append(root)
        _current_trace.set(trace)
        _current_span.set(root)
        _current_client.set(self)
        return trace

    def _record_error(self, exc: BaseException) -> None:
        payload = error_payload(exc)
        trace = _current_trace.get()
        span = _current_span.get()
        if span is not None:
            span.status = "error"
            span.error = payload
        if trace is not None:
            trace.status = "error"
            trace.error = payload

    def _finish_trace(self) -> None:
        trace = _current_trace.get()
        span = _current_span.get()
        if trace is None:
            return
        ended = utc_now()
        if span is not None and span.ended_at is None:
            span.ended_at = ended
            if span.status == "running":
                span.status = "ok" if trace.status != "error" else "error"
            if span.output is None and trace.output is not None:
                span.output = trace.output
        trace.ended_at = ended
        if trace.status == "running":
            trace.status = "ok"
        self.last_trace = trace
        self.last_export_error = None
        try:
            if self.export_enabled or self.exporter is self.memory:
                self.exporter.export(trace)
            else:
                self.memory.export(trace)
        except TraceExportError as exc:
            self.last_export_error = str(exc)
            self.memory.export(trace)
            raise
        finally:
            _current_trace.set(None)
            _current_span.set(None)
            _current_client.set(None)


def _call_input(fn: Callable[..., Any], args: tuple[Any, ...], kwargs: dict[str, Any]) -> dict[str, Any]:
    try:
        bound = inspect.signature(fn).bind_partial(*args, **kwargs)
        bound.apply_defaults()
        return {key: to_jsonable(value) for key, value in bound.arguments.items()}
    except TypeError:
        return {"args": to_jsonable(args), "kwargs": to_jsonable(kwargs)}


def get_client() -> AgentOps | None:
    return _current_client.get()
