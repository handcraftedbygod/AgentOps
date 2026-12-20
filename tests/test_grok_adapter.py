import json

import httpx
import pytest

from agentops.catalog import DEFAULT_MODEL, estimate_cost_usd, resolve_model
from agentops.grok import GrokClient, extract_output_text, function_calls


def test_verified_catalog_contains_official_flagship() -> None:
    entry = resolve_model("grok-4.7")
    assert entry is not None
    assert entry["id"] == DEFAULT_MODEL
    assert "grok-4.7-latest" in entry["aliases"]
    assert entry["input_per_million"] == 2.00
    assert entry["cached_input_per_million"] == 0.50
    assert entry["output_per_million"] == 6.00
    # 100k tokens stays under the 200k long-context threshold.
    cost = estimate_cost_usd("grok-4.7", input_tokens=100_000, output_tokens=100_000)
    assert cost == 0.80
    long_cost = estimate_cost_usd("grok-4.7", input_tokens=200_000, output_tokens=0)
    assert long_cost == 0.80
    assert estimate_cost_usd("not-a-real-model", input_tokens=10, output_tokens=10) is None


def test_grok_client_succeeds_with_key_and_mocked_transport(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XAI_API_KEY", "test-key")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/responses")
        assert request.headers["Authorization"] == "Bearer test-key"
        body = json.loads(request.content.decode())
        assert body["model"] == "grok-4.7"
        return httpx.Response(
            200,
            json={
                "id": "resp_123",
                "model": "grok-4.7",
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "role": "assistant",
                        "content": [{"type": "output_text", "text": "Tallinn"}],
                    }
                ],
                "usage": {"input_tokens": 10, "output_tokens": 2, "input_tokens_details": {"cached_tokens": 0}},
            },
        )

    transport = httpx.MockTransport(handler)
    http = httpx.Client(transport=transport)
    client = GrokClient(http=http, base_url="https://api.grok.com/v1")
    response = client.complete("What is the capital of Estonia?")
    assert extract_output_text(response) == "Tallinn"
    assert function_calls(response) == []
