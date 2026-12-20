from pathlib import Path

from fastapi.testclient import TestClient

from agentops.benchmark import run_benchmark
from agentops.credentials import credentials_available
from agentops.regression import record_dataset_run
from agentops.server import create_app
from agentops.store import TraceStore


def test_benchmark_runs_two_prompt_versions_on_real_dataset() -> None:
    result = run_benchmark(export=False)
    assert result["dataset_label"] == "demo-data"
    assert len(result["local"]) == 2
    versions = {item["prompt_version"] for item in result["local"]}
    assert versions == {"prompt-v1", "prompt-v2"}
    for item in result["local"]:
        assert len(item["cases"]) == 3
        assert item["mean_latency_ms"] is not None
        for case in item["cases"]:
            assert case["trace_id"]
            assert case["latency_ms"] is not None
            assert case["status"] == "ok"
    v1 = next(item for item in result["local"] if item["prompt_version"] == "prompt-v1")
    v2 = next(item for item in result["local"] if item["prompt_version"] == "prompt-v2")
    assert v1["cases"][0]["output"]["answer"] == "Tallinn"
    assert v2["cases"][0]["output"]["answer"] == "The capital is Tallinn."
    if credentials_available():
        assert result["grok"]["status"] == "ran"
        assert result["grok"]["cases"]
    else:
        assert result["grok"]["status"] == "not_run"
        assert "Grok side was not run" in result["grok"]["reason"]


def test_regression_flags_worse_score(tmp_path: Path) -> None:
    store = TraceStore(tmp_path / "reg.db")
    first = record_dataset_run(
        store,
        dataset_id="demo-data",
        agent="demo-local",
        prompt_version="prompt-v1",
        score=1.0,
    )
    second = record_dataset_run(
        store,
        dataset_id="demo-data",
        agent="demo-local",
        prompt_version="prompt-v1",
        score=0.5,
    )
    third = record_dataset_run(
        store,
        dataset_id="demo-data",
        agent="demo-local",
        prompt_version="prompt-v1",
        score=0.75,
    )
    assert first["regressed"] is False
    assert first["previous_score"] is None
    assert second["regressed"] is True
    assert second["previous_score"] == 1.0
    assert third["regressed"] is False
    assert third["previous_score"] == 0.5


def test_benchmark_endpoint_stores_real_runs(tmp_path: Path) -> None:
    client = TestClient(create_app(tmp_path / "bench.db"))
    response = client.post("/v1/benchmark")
    assert response.status_code == 200
    payload = response.json()
    listed = client.get("/v1/benchmarks").json()["benchmarks"]
    assert listed[0]["id"] == payload["id"]
    traces = client.get("/v1/traces?limit=20").json()["traces"]
    assert len(traces) >= 6
    overview = client.get("/v1/overview").json()
    assert overview["latest_benchmark"]["id"] == payload["id"]
    second = client.post("/v1/benchmark").json()
    for item in second["local"]:
        assert item["regression"]["previous_score"] is not None
        assert item["regression"]["regressed"] is False
