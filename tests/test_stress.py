from pathlib import Path

from fastapi.testclient import TestClient

from agentops.server import create_app
from agentops.stress import replay_trace, run_stress


def test_malformed_tool_records_failed_trace() -> None:
    result = run_stress("malformed_tool", export=False)
    assert result["trace_id"]
    assert result["trace"]["status"] == "error"
    assert result["error"]["type"] == "TypeError"
    tool = [span for span in result["trace"]["spans"] if span["kind"] == "tool"][0]
    assert isinstance(tool["output"], str)
    assert tool["output"].startswith("MALFORMED:")
    assert result["trace"]["metadata"]["stress_scenario"] == "malformed_tool"
    assert result["evaluation"]["passed"] is False


def test_slow_tool_records_latency() -> None:
    result = run_stress("slow_tool", export=False)
    assert result["trace"]["status"] == "ok"
    tool = [span for span in result["trace"]["spans"] if span["kind"] == "tool"][0]
    assert tool["output"]["answer"] == "Tallinn"
    started = tool["started_at"]
    ended = tool["ended_at"]
    assert started and ended
    from datetime import datetime

    elapsed = (datetime.fromisoformat(ended) - datetime.fromisoformat(started)).total_seconds()
    assert elapsed >= 0.3
    assert result["trace"]["metadata"]["stress_scenario"] == "slow_tool"


def test_missing_key_stress_records_real_failure() -> None:
    result = run_stress("missing_key", export=False)
    assert result["trace"]["status"] == "error"
    assert result["error"]["type"] == "MissingCredentialsError"
    assert "GROK_API_KEY or XAI_API_KEY" in result["error"]["message"]
    assert result["trace"]["metadata"]["injected_missing_key"] is True


def test_replay_uses_same_input_and_scenario() -> None:
    first = run_stress("malformed_tool", question="What is the capital of France?", export=False)
    replayed = replay_trace(first["trace"], export=False)
    assert replayed["replay_of"] == first["trace_id"]
    assert replayed["replay_input"]["question"] == "What is the capital of France?"
    assert replayed["replay_input"]["stress_scenario"] == "malformed_tool"
    assert replayed["trace"]["metadata"]["question"] == "What is the capital of France?"
    assert replayed["trace"]["status"] == "error"
    assert replayed["trace_id"] != first["trace_id"]


def test_stress_and_replay_endpoints(tmp_path: Path) -> None:
    client = TestClient(create_app(tmp_path / "stress.db"))
    failed = client.post("/v1/stress/malformed_tool", json={"question": "What is the capital of Estonia?"})
    assert failed.status_code == 200
    body = failed.json()
    assert body["trace"]["status"] == "error"
    replay = client.post(f"/v1/traces/{body['trace_id']}/replay")
    assert replay.status_code == 200
    replayed = replay.json()
    assert replayed["replay_of"] == body["trace_id"]
    stored = client.get(f"/v1/traces/{replayed['trace_id']}").json()
    assert stored["metadata"]["replay_of"] == body["trace_id"]
    overview = client.get("/v1/overview").json()
    assert overview["error_count"] >= 2
