import json

import httpx
import pytest

from agentops.catalog import DEFAULT_BASE_URL, cost_breakdown, estimate_cost_usd, provider_cost_usd
from agentops.client import AgentOps
from agentops.export import MemoryExporter
from agentops.grok import GrokClient, function_calls


def test_official_default_base_url() -> None:
    assert DEFAULT_BASE_URL == "https://api.grok.com/v1"
    client = GrokClient()
    assert client.base_url == "https://api.grok.com/v1"


def test_cached_and_alias_cost_estimation() -> None:
    cost = estimate_cost_usd("grok-4.7-latest", input_tokens=1000, output_tokens=1000, cached_tokens=400)
    # 600 uncached * 2.00 + 400 cached * 0.50 + 1000 output * 6.00, per million
    assert cost == 0.0074
    ticks_cost = provider_cost_usd({"cost_in_usd_ticks": 37756000})
    assert ticks_cost == 0.0037756
    breakdown = cost_breakdown(
        "grok-4.7",
        {"input_tokens": 10, "output_tokens": 2, "cost_in_usd_ticks": 158500},
    )
    assert breakdown["provider_cost_usd"] == 0.00001585
    assert breakdown["cost_source"] == "provider"
    assert breakdown["estimated_cost_usd"] is not None


def test_tool_loop_and_traced_cost(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XAI_API_KEY", "test-key")
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        body = json.loads(request.content.decode())
        if calls["n"] == 1:
            return httpx.Response(
                200,
                json={
                    "id": "resp_1",
                    "model": "grok-4.7",
                    "status": "completed",
                    "output": [
                        {
                            "type": "function_call",
                            "name": "lookup_fact",
                            "call_id": "call_1",
                            "arguments": "{\"question\": \"Estonia\"}",
                        }
                    ],
                    "usage": {
                        "input_tokens": 11,
                        "output_tokens": 4,
                        "cost_in_usd_ticks": 20000000,
                    },
                },
            )
        assert any(item.get("type") == "function_call_output" for item in body["input"])
        return httpx.Response(
            200,
            json={
                "id": "resp_2",
                "model": "grok-4.7",
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "role": "assistant",
                        "content": [{"type": "output_text", "text": "Tallinn"}],
                    }
                ],
                "usage": {"input_tokens": 20, "output_tokens": 3, "cost_in_usd_ticks": 10000000},
            },
        )

    ops = AgentOps(exporter=MemoryExporter(), export=True)
    http = httpx.Client(transport=httpx.MockTransport(handler))
    client = GrokClient(ops=ops, http=http, base_url="https://api.grok.com/v1")

    @ops.trace(name="grok-tools")
    def run() -> str:
        response = client.run_with_tools(
            "capital?",
            tools=[{"type": "function", "name": "lookup_fact", "parameters": {"type": "object"}}],
            handlers={"lookup_fact": lambda question: {"answer": "Tallinn", "question": question}},
        )
        return client.output_text(response)

    assert run() == "Tallinn"
    trace = ops.last_trace
    assert trace is not None
    llm_spans = [span for span in trace.spans if span.kind == "llm"]
    tool_spans = [span for span in trace.spans if span.kind == "tool"]
    assert len(llm_spans) == 2
    assert tool_spans[0].output["answer"] == "Tallinn"
    assert llm_spans[0].metadata["provider_cost_usd"] == 0.002
    assert llm_spans[0].metadata["cost_source"] == "provider"
    assert llm_spans[0].metadata["estimated_cost_usd"] is not None
    assert function_calls({"output": []}) == []
