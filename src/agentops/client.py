"""First-class Python SDK: traces, nested spans, tools, errors, metadata."""

from __future__ import annotations

import functools
import inspect
import os
from contextvars import ContextVar, Token
from typing import Any, Callable, TypeVar

from agentops.errors import TraceExportError
from agentops.export import CompositeExporter, Exporter, HttpExporter, MemoryExporter
from agentops.records import Span, Trace, new_id, utc_now
from agentops.serialize import error_payload, to_jsonable

F = TypeVar("F", bound=Callable[..., Any])

_current_client: ContextVar[AgentOps | None] = ContextVar("agentops_client", default=None)
_current_trace: ContextVar[Trace | None] = ContextVar("agentops_trace", default=None)
_current_span: ContextVar[Span | None] = ContextVar("agentops_span", default=None)
_last_finished: ContextVar[Trace | None] = ContextVar("agentops_last_finished", default=None)
_trace_tokens: ContextVar[tuple[Token, Token, Token] | None] = ContextVar("agentops_trace_tokens", default=None)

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
        if isinstance(exporter, MemoryExporter):
            self.memory = exporter
        else:
            self.memory = MemoryExporter()
        if exporter is not None:
            self.exporter: Exporter = exporter
        elif export:
            self.exporter = CompositeExporter(self.memory, HttpExporter(self.endpoint))
        else:
            self.exporter = self.memory
        self._last_trace: Trace | None = None
        self.last_export_error: str | None = None

    @property
    def last_trace(self) -> Trace | None:
        finished = _last_finished.get()
        if finished is not None and (
            finished is self._last_trace or finished.id in self.memory.traces
        ):
            return finished
        return self._last_trace

    @last_trace.setter
    def last_trace(self, value: Trace | None) -> None:
        self._last_trace = value
        _last_finished.set(value)

    def trace(
        self,
        _fn: F | None = None,
        *,
        name: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> F | Callable[[F], F]:
        """Decorate a function so each call becomes a trace, or a nested span if one is active."""

        def decorator(fn: F) -> F:
            span_name = name or fn.__name__
            if inspect.iscoroutinefunction(fn):

                @functools.wraps(fn)
                async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                    return await self._invoke_async(
                        fn,
                        args,
                        kwargs,
                        kind="function",
                        span_name=span_name,
                        metadata=metadata,
                        as_trace=True,
                    )

                return async_wrapper  # type: ignore[return-value]

            @functools.wraps(fn)
            def wrapper(*args: Any, **kwargs: Any) -> Any:
                return self._invoke_sync(
                    fn,
                    args,
                    kwargs,
                    kind="function",
                    span_name=span_name,
                    metadata=metadata,
                    as_trace=True,
                )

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
            span_name = name or fn.__name__
            if inspect.iscoroutinefunction(fn):

                @functools.wraps(fn)
                async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                    return await self._invoke_async(
                        fn,
                        args,
                        kwargs,
                        kind="tool",
                        span_name=span_name,
                        metadata=metadata,
                        as_trace=False,
                    )

                return async_wrapper  # type: ignore[return-value]

            @functools.wraps(fn)
            def wrapper(*args: Any, **kwargs: Any) -> Any:
                return self._invoke_sync(
                    fn,
                    args,
                    kwargs,
                    kind="tool",
                    span_name=span_name,
                    metadata=metadata,
                    as_trace=False,
                )

            return wrapper  # type: ignore[return-value]

        if _fn is not None:
            return decorator(_fn)
        return decorator

    def start_trace(
        self,
        name: str,
        *,
        metadata: dict[str, Any] | None = None,
        input: Any = None,
    ) -> "_TraceContext":
        return _TraceContext(self, name, metadata=metadata, input=input)

    def span(
        self,
        name: str,
        *,
        kind: str = "span",
        metadata: dict[str, Any] | None = None,
        input: Any = None,
    ) -> "_SpanContext":
        return _SpanContext(self, name, kind=kind, metadata=metadata, input=input)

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

    def set_usage(
        self,
        usage: dict[str, Any],
        *,
        model: str | None = None,
        estimated_cost_usd: float | None = None,
        provider_cost_usd: float | None = None,
    ) -> None:
        """Attach token usage and cost to the current span. For custom agent instrumentation."""
        span = _current_span.get()
        if span is None:
            raise RuntimeError("ops.set_usage() requires an active span.")
        span.metadata["usage"] = to_jsonable(usage)
        if model:
            span.metadata["model"] = model
        if estimated_cost_usd is not None:
            span.metadata["estimated_cost_usd"] = estimated_cost_usd
        if provider_cost_usd is not None:
            span.metadata["provider_cost_usd"] = provider_cost_usd
        if provider_cost_usd is not None:
            span.metadata["cost_source"] = "provider"
            span.metadata["cost_usd"] = provider_cost_usd
        elif estimated_cost_usd is not None:
            span.metadata["cost_source"] = "estimate"
            span.metadata["cost_usd"] = estimated_cost_usd

    def current_trace_id(self) -> str | None:
        trace = _current_trace.get()
        return trace.id if trace is not None else None

    def current_trace(self) -> Trace | None:
        return _current_trace.get()

    def _invoke_sync(
        self,
        fn: Callable[..., Any],
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
        *,
        kind: str,
        span_name: str,
        metadata: dict[str, Any] | None,
        as_trace: bool,
    ) -> Any:
        call_input = _call_input(fn, args, kwargs)
        if as_trace and _current_trace.get() is None:
            with self.start_trace(span_name, metadata=metadata, input=call_input) as trace:
                result = fn(*args, **kwargs)
                trace.output = to_jsonable(result)
                root = _current_span.get()
                if root is not None:
                    root.output = trace.output
                return result
        started_here = False
        if not as_trace and _current_trace.get() is None:
            started_here = True
            self._begin_trace(span_name, metadata=metadata, input=call_input)
        user_exc: BaseException | None = None
        try:
            with self.span(span_name, kind=kind if not as_trace else "function", metadata=metadata, input=call_input) as span:
                result = fn(*args, **kwargs)
                span.output = to_jsonable(result)
                return result
        except BaseException as exc:
            user_exc = exc
            if started_here:
                self._record_error(exc)
            raise
        finally:
            if started_here:
                self._finish_trace(user_exc=user_exc)

    async def _invoke_async(
        self,
        fn: Callable[..., Any],
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
        *,
        kind: str,
        span_name: str,
        metadata: dict[str, Any] | None,
        as_trace: bool,
    ) -> Any:
        call_input = _call_input(fn, args, kwargs)
        if as_trace and _current_trace.get() is None:
            async with self.start_trace(span_name, metadata=metadata, input=call_input) as trace:
                result = await fn(*args, **kwargs)
                trace.output = to_jsonable(result)
                root = _current_span.get()
                if root is not None:
                    root.output = trace.output
                return result
        started_here = False
        if not as_trace and _current_trace.get() is None:
            started_here = True
            self._begin_trace(span_name, metadata=metadata, input=call_input)
        user_exc: BaseException | None = None
        try:
            async with self.span(
                span_name,
                kind=kind if not as_trace else "function",
                metadata=metadata,
                input=call_input,
            ) as span:
                result = await fn(*args, **kwargs)
                span.output = to_jsonable(result)
                return result
        except BaseException as exc:
            user_exc = exc
            if started_here:
                self._record_error(exc)
            raise
        finally:
            if started_here:
                self._finish_trace(user_exc=user_exc)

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
        tokens = (
            _current_trace.set(trace),
            _current_span.set(root),
            _current_client.set(self),
        )
        _trace_tokens.set(tokens)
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

    def _finish_trace(self, *, user_exc: BaseException | None = None) -> None:
        trace = _current_trace.get()
        if trace is None:
            return
        ended = utc_now()
        for span in trace.spans:
            if span.ended_at is None:
                span.ended_at = ended
                if span.status == "running":
                    span.status = "error" if trace.status == "error" else "ok"
                if span.output is None and span.parent_id is None and trace.output is not None:
                    span.output = trace.output
        if any(span.status == "error" for span in trace.spans) and trace.status == "running":
            trace.status = "error"
            if trace.error is None:
                failed = next((span.error for span in reversed(trace.spans) if span.error), None)
                trace.error = failed
        trace.ended_at = ended
        if trace.status == "running":
            trace.status = "ok"
        self.last_trace = trace
        self.last_export_error = None
        export_error: TraceExportError | None = None
        try:
            if self.export_enabled or self.exporter is self.memory:
                self.exporter.export(trace)
            else:
                self.memory.export(trace)
        except TraceExportError as exc:
            self.last_export_error = str(exc)
            self.memory.export(trace)
            export_error = exc
        finally:
            tokens = _trace_tokens.get()
            if tokens is not None:
                trace_token, span_token, client_token = tokens
                _current_trace.reset(trace_token)
                _current_span.reset(span_token)
                _current_client.reset(client_token)
                _trace_tokens.set(None)
            else:
                _current_trace.set(None)
                _current_span.set(None)
                _current_client.set(None)
        if export_error is not None and user_exc is None:
            raise export_error


class _TraceContext:
    def __init__(
        self,
        client: AgentOps,
        name: str,
        *,
        metadata: dict[str, Any] | None,
        input: Any,
    ) -> None:
        self.client = client
        self.name = name
        self.metadata = metadata
        self.input = input
        self.trace: Trace | None = None
        self.user_exc: BaseException | None = None

    def __enter__(self) -> Trace:
        self.trace = self.client._begin_trace(self.name, metadata=self.metadata, input=self.input)
        return self.trace

    def __exit__(self, exc_type: Any, exc: BaseException | None, tb: Any) -> bool:
        self.user_exc = exc
        if exc is not None:
            self.client._record_error(exc)
        self.client._finish_trace(user_exc=exc)
        return False

    async def __aenter__(self) -> Trace:
        return self.__enter__()

    async def __aexit__(self, exc_type: Any, exc: BaseException | None, tb: Any) -> bool:
        return self.__exit__(exc_type, exc, tb)


class _SpanContext:
    def __init__(
        self,
        client: AgentOps,
        name: str,
        *,
        kind: str,
        metadata: dict[str, Any] | None,
        input: Any,
    ) -> None:
        self.client = client
        self.name = name
        self.kind = kind
        self.metadata = metadata
        self.input = input
        self.span: Span | None = None
        self._span_token: Token | None = None
        self._client_token: Token | None = None

    def __enter__(self) -> Span:
        trace = _current_trace.get()
        if trace is None:
            raise RuntimeError("ops.span() requires an active trace. Call it inside @ops.trace or ops.start_trace().")
        parent = _current_span.get()
        span = Span(
            id=new_id(),
            trace_id=trace.id,
            parent_id=parent.id if parent is not None else None,
            name=self.name,
            kind=self.kind,
            started_at=utc_now(),
            input=to_jsonable(self.input) if self.input is not None else None,
            metadata=dict(self.metadata or {}),
        )
        trace.spans.append(span)
        self.span = span
        self._span_token = _current_span.set(span)
        self._client_token = _current_client.set(self.client)
        return span

    def __exit__(self, exc_type: Any, exc: BaseException | None, tb: Any) -> bool:
        span = self.span
        if span is not None:
            if exc is not None:
                span.status = "error"
                span.error = error_payload(exc)
            elif span.status == "running":
                span.status = "ok"
            span.ended_at = utc_now()
        if self._span_token is not None:
            _current_span.reset(self._span_token)
        if self._client_token is not None:
            _current_client.reset(self._client_token)
        return False

    async def __aenter__(self) -> Span:
        return self.__enter__()

    async def __aexit__(self, exc_type: Any, exc: BaseException | None, tb: Any) -> bool:
        return self.__exit__(exc_type, exc, tb)


def _call_input(fn: Callable[..., Any], args: tuple[Any, ...], kwargs: dict[str, Any]) -> dict[str, Any]:
    try:
        bound = inspect.signature(fn).bind_partial(*args, **kwargs)
        bound.apply_defaults()
        payload = {}
        for key, value in bound.arguments.items():
            if key in {"self", "cls"}:
                payload[key] = type(value).__name__
                continue
            payload[key] = to_jsonable(value)
        return payload
    except TypeError:
        return {"args": to_jsonable(args), "kwargs": to_jsonable(kwargs)}


def get_client() -> AgentOps | None:
    return _current_client.get()
