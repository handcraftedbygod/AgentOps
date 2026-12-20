from pathlib import Path

from fastapi.testclient import TestClient

from agentops.demo_agent import run_local_demo
from agentops.insights import failure_patterns, recommendations
from agentops.server import create_app
from agentops.store import TraceStore
from agentops.stress import run_stress


def test_unknown_question_does_not_use_tallinn_as_ground_truth() -> None:
    result = run_local_demo(question="What is the capital of Atlantis?", export=False, catch_errors=True)
    assert result["evaluation"]["expected"]["known_city"] is None
    assert result["evaluation"]["passed"] is True
    assert result["trace"]["status"] == "error"


def test_user_dataset_benchmark_runs_real_cases(tmp_path: Path) -> None:
    client = TestClient(create_app(tmp_path / "data.db"))
    created = client.post(
        "/v1/datasets",
        json={
            "name": "User capitals",
            "cases": [
                {"id": "france", "question": "What is the capital of France?", "expected_answer": "Paris"}
            ],
        },
    )
    assert created.status_code == 200
    dataset_id = created.json()["id"]
    listed = client.get("/v1/datasets").json()["datasets"]
    assert any(item["id"] == "demo-data" for item in listed)
    bench = client.post("/v1/benchmark", json={"dataset_id": dataset_id})
    assert bench.status_code == 200
    payload = bench.json()
    assert payload["dataset_id"] == dataset_id
    assert payload["local"][0]["cases"][0]["trace_id"]
    stored = client.get(f"/v1/traces/{payload['local'][0]['cases'][0]['trace_id']}")
    assert stored.status_code == 200


def test_insights_are_derived_from_stored_failures(tmp_path: Path) -> None:
    store = TraceStore(tmp_path / "insights.db")
    failed = run_stress("malformed_tool", export=False)
    store.put_trace(failed["trace"])
    store.put_evaluation(failed["evaluation"])
    patterns = failure_patterns(store)
    recs = recommendations(store)
    assert patterns["error_trace_count"] >= 1
    assert any(item["key"] == "TypeError" for item in patterns["by_error_type"])
    assert recs["sample_size"] >= 1
    assert "fabricated" in recs["note"]
