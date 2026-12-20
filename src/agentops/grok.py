"""Grok adapter for the official xAI / Grok Responses API.

Docs:
- https://docs.grok.com/developers/quickstart
- https://docs.grok.com/developers/rest-api-reference/inference/responses
- https://docs.grok.com/developers/tools/function-calling
"""

from __future__ import annotations

import json
import os
from typing import Any, Callable

import httpx

from agentops.catalog import DEFAULT_BASE_URL, DEFAULT_MODEL, estimate_cost_usd
from agentops.client import AgentOps
from agentops.credentials import require_api_key
from agentops.errors import GrokAPIError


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
    ) -> None:
        self.ops = ops
        self.model = model
        self.base_url = (base_url or os.environ.get("AGENTOPS_GROK_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        self.timeout = timeout
        self._http = http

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
                        "call_id": call["call_id"],
                        "output": result if isinstance(result, str) else json.dumps(result),
                    }
                )
        if last is None:
            raise GrokAPIError("Grok tool loop produced no response")
        return last

    def output_text(self, response: dict[str, Any]) -> str:
        return extract_output_text(response)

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
            with self.ops.span(name, kind="tool", input=args, metadata={"tool_call_id": call.get("call_id")}):
                result = handler(**args) if isinstance(args, dict) else handler(args)
                return result
        return handler(**args) if isinstance(args, dict) else handler(args)

    def _traced_request(self, payload: dict[str, Any], *, metadata: dict[str, Any] | None) -> dict[str, Any]:
        span_meta = {"provider": "grok", "model": self.model, "base_url": self.base_url}
        if metadata:
            span_meta.update(metadata)
        if self.ops is None:
            return self._request(payload)
        with self.ops.span("grok.responses", kind="llm", input={"model": self.model}, metadata=span_meta) as span:
            response = self._request(payload)
            usage = _usage(response)
            cost = None
            if usage:
                cost = estimate_cost_usd(
                    str(response.get("model") or self.model),
                    input_tokens=int(usage.get("input_tokens") or usage.get("prompt_tokens") or 0),
                    output_tokens=int(usage.get("output_tokens") or usage.get("completion_tokens") or 0),
                    cached_tokens=int((usage.get("input_tokens_details") or {}).get("cached_tokens") or 0),
                )
            span.output = {
                "id": response.get("id"),
                "model": response.get("model"),
                "status": response.get("status"),
                "text": extract_output_text(response),
                "usage": usage,
                "estimated_cost_usd": cost,
            }
            span.metadata["usage"] = usage
            span.metadata["estimated_cost_usd"] = cost
            return response

    def _request(self, payload: dict[str, Any]) -> dict[str, Any]:
        key = require_api_key()
        url = f"{self.base_url}/responses"
        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        }
        client = self._http or httpx.Client(timeout=self.timeout)
        close = self._http is None
        try:
            response = client.post(url, headers=headers, json=payload)
        except httpx.HTTPError as exc:
            raise GrokAPIError(f"Grok API request failed: {exc}") from exc
        finally:
            if close:
                client.close()
        if response.status_code >= 400:
            raise GrokAPIError(
                f"Grok API returned HTTP {response.status_code}: {response.text}",
                status_code=response.status_code,
                body=response.text,
            )
        data = response.json()
        if not isinstance(data, dict):
            raise GrokAPIError("Grok API returned a non-object JSON body")
        return data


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
