"""Grok adapter for the official xAI / Grok Responses API.

Docs:
- https://docs.grok.com/developers/quickstart
- https://docs.grok.com/developers/rest-api-reference/inference/responses
- https://docs.grok.com/developers/tools/function-calling
- https://docs.grok.com/developers/cost-tracking
"""

from __future__ import annotations

import json
import os
import time
from typing import Any, Callable

import httpx

from agentops.catalog import DEFAULT_BASE_URL, DEFAULT_MODEL, cost_breakdown
from agentops.client import AgentOps
from agentops.credentials import require_api_key
from agentops.errors import GrokAPIError
from agentops.serialize import to_jsonable

RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class GrokClient:
    """Call the official Responses API. The key is read from the environment."""

    def __init__(
        self,
        *,
        ops: AgentOps | None = None,
        model: str = DEFAULT_MODEL,
        base_url: str | None = None,
        timeout: float = 120.0,
        http: httpx.Client | None = None,
        retries: int = 2,
    ) -> None:
        self.ops = ops
        self.model = model
        self.base_url = (base_url or os.environ.get("AGENTOPS_GROK_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        self.timeout = timeout
        self.retries = max(retries, 0)
        self._http = http
        self._owns_http = http is None

    def complete(
        self,
        prompt: str | list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        instructions: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create one Responses API completion and record an llm span when tracing."""
        payload: dict[str, Any] = {
            "model": self.model,
            "input": prompt,
        }
        if tools:
            payload["tools"] = tools
        if instructions:
            payload["instructions"] = instructions
        return self._traced_request(payload, metadata=metadata)

    def run_with_tools(
        self,
        prompt: str,
        *,
        tools: list[dict[str, Any]],
        handlers: dict[str, Callable[..., Any]],
        instructions: str | None = None,
        max_turns: int = 4,
    ) -> dict[str, Any]:
        """Run a tool loop: model call, local tool execution, model follow-up."""
        conversation: list[dict[str, Any]] = [{"role": "user", "content": prompt}]
        last: dict[str, Any] | None = None
        for _ in range(max_turns):
            last = self.complete(conversation, tools=tools, instructions=instructions)
            calls = function_calls(last)
            if not calls:
                return last
            conversation.extend(_output_as_input(last))
            for call in calls:
                result = self._run_tool(call, handlers)
                conversation.append(
                    {
                        "type": "function_call_output",
                        "call_id": call.get("call_id") or call.get("id"),
                        "output": result if isinstance(result, str) else json.dumps(result),
                    }
                )
        if last is None:
            raise GrokAPIError("Grok tool loop produced no response")
        if function_calls(last):
            raise GrokAPIError(
                f"Grok tool loop stopped after {max_turns} turns with unfinished function calls",
                body=json.dumps({"status": "max_turns_exceeded", "response_id": last.get("id")}),
            )
        return last

    def output_text(self, response: dict[str, Any]) -> str:
        return extract_output_text(response)

    def close(self) -> None:
        if self._owns_http and self._http is not None:
            self._http.close()
            self._http = None

    def _run_tool(self, call: dict[str, Any], handlers: dict[str, Callable[..., Any]]) -> Any:
        name = call.get("name") or ""
        raw_args = call.get("arguments") or "{}"
        try:
            args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
        except json.JSONDecodeError:
            args = {"raw": raw_args}
        handler = handlers.get(name)
        if handler is None:
            return {"error": f"Unknown function: {name}"}
        if self.ops is not None and self.ops.current_trace() is not None:
            with self.ops.span(name, kind="tool", input=args, metadata={"tool_call_id": call.get("call_id") or call.get("id")}) as span:
                try:
                    result = handler(**args) if isinstance(args, dict) else handler(args)
                except Exception as exc:
                    span.output = {"error": type(exc).__name__, "message": str(exc)}
                    raise
                span.output = to_jsonable(result)
                return result
        try:
            return handler(**args) if isinstance(args, dict) else handler(args)
        except Exception as exc:
            return {"error": type(exc).__name__, "message": str(exc)}

    def _traced_request(self, payload: dict[str, Any], *, metadata: dict[str, Any] | None) -> dict[str, Any]:
        span_meta = {"provider": "grok", "model": self.model, "base_url": self.base_url}
        if metadata:
            span_meta.update(metadata)
        tracing = self.ops is not None and self.ops.current_trace() is not None
        if not tracing:
            return self._request(payload)
        assert self.ops is not None
        with self.ops.span("grok.responses", kind="llm", input={"model": self.model}, metadata=span_meta) as span:
            response = self._request(payload)
            usage = _usage(response)
            costs = cost_breakdown(str(response.get("model") or self.model), usage or None)
            span.output = {
                "id": response.get("id"),
                "model": response.get("model"),
                "status": response.get("status"),
                "text": extract_output_text(response),
                "usage": usage,
                "estimated_cost_usd": costs["estimated_cost_usd"],
                "provider_cost_usd": costs["provider_cost_usd"],
                "cost_usd": costs["cost_usd"],
                "cost_source": costs["cost_source"],
            }
            span.metadata["usage"] = usage
            span.metadata["estimated_cost_usd"] = costs["estimated_cost_usd"]
            span.metadata["provider_cost_usd"] = costs["provider_cost_usd"]
            span.metadata["cost_usd"] = costs["cost_usd"]
            span.metadata["cost_source"] = costs["cost_source"]
            return response

    def _request(self, payload: dict[str, Any]) -> dict[str, Any]:
        key = require_api_key()
        url = f"{self.base_url}/responses"
        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        }
        client = self._client()
        last_error: Exception | None = None
        attempts = self.retries + 1
        for attempt in range(attempts):
            try:
                response = client.post(url, headers=headers, json=payload)
            except httpx.HTTPError as exc:
                last_error = GrokAPIError(f"Grok API request failed: {exc}")
                if attempt + 1 >= attempts:
                    raise last_error from exc
                time.sleep(0.2 * (attempt + 1))
                continue
            if response.status_code in RETRYABLE_STATUS and attempt + 1 < attempts:
                time.sleep(_retry_delay(response, attempt))
                continue
            if response.status_code >= 400:
                raise GrokAPIError(
                    f"Grok API returned HTTP {response.status_code}: {response.text}",
                    status_code=response.status_code,
                    body=response.text,
                )
            try:
                data = response.json()
            except ValueError as exc:
                raise GrokAPIError("Grok API returned a non-JSON body", status_code=response.status_code, body=response.text) from exc
            if not isinstance(data, dict):
                raise GrokAPIError("Grok API returned a non-object JSON body")
            return data
        if last_error is not None:
            raise last_error
        raise GrokAPIError("Grok API request failed")

    def _client(self) -> httpx.Client:
        if self._http is None:
            self._http = httpx.Client(timeout=self.timeout)
            self._owns_http = True
        return self._http


def function_calls(response: dict[str, Any]) -> list[dict[str, Any]]:
    calls = []
    for item in response.get("output") or []:
        if isinstance(item, dict) and item.get("type") == "function_call":
            calls.append(item)
    return calls


def extract_output_text(response: dict[str, Any]) -> str:
    if isinstance(response.get("output_text"), str) and response["output_text"]:
        return response["output_text"]
    chunks: list[str] = []
    for item in response.get("output") or []:
        if not isinstance(item, dict):
            continue
        if item.get("type") == "message":
            for part in item.get("content") or []:
                if isinstance(part, dict) and part.get("type") in {"output_text", "text"}:
                    text = part.get("text")
                    if isinstance(text, str):
                        chunks.append(text)
        elif item.get("type") in {"output_text", "text"} and isinstance(item.get("text"), str):
            chunks.append(item["text"])
    return "".join(chunks)


def _usage(response: dict[str, Any]) -> dict[str, Any]:
    usage = response.get("usage")
    return usage if isinstance(usage, dict) else {}


def _output_as_input(response: dict[str, Any]) -> list[dict[str, Any]]:
    items = []
    for item in response.get("output") or []:
        if isinstance(item, dict):
            items.append(item)
    return items


def _retry_delay(response: httpx.Response, attempt: int) -> float:
    header = response.headers.get("Retry-After")
    if header:
        try:
            return min(float(header), 5.0)
        except ValueError:
            pass
    return 0.2 * (attempt + 1)
