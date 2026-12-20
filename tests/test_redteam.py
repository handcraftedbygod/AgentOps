from pathlib import Path

from fastapi.testclient import TestClient

from agentops.redteam import run_redteam
from agentops.server import create_app
from agentops.stress import replay_trace


def test_redteam_writes_reproducible_failure_report() -> None:
    report = run_redteam(export=False)
    assert report["dataset_label"] == "demo-data"
    assert report["case_count"] == 4
    assert report["failure_count"] >= 1
    assert report["failures"]
    failure = report["failures"][0]
    assert failure["trace_id"]
    assert failure["replay"]["command"].startswith("agentops replay ")
    case = next(item for item in report["cases"] if item["case_id"] == failure["case_id"])
    assert case["trace_id"] == failure["trace_id"]
    replayed = replay_trace(
        {
            "id": case["trace_id"],
            "metadata": {"question": case["question"]},
            "input": {"question": case["question"]},
        },
        export=False,
    )
    assert replayed["trace"]["status"] == "error" or replayed["evaluation"]["passed"] is False
    assert replayed["replay_input"]["question"] == case["question"]


def test_redteam_endpoint_stores_report(tmp_path: Path) -> None:
    client = TestClient(create_app(tmp_path / "red.db"))
    response = client.post("/v1/redteam")
    assert response.status_code == 200
    report = response.json()
    stored = client.get(f"/v1/redteam/{report['id']}")
    assert stored.status_code == 200
    failure = report["failures"][0]
    replay = client.post(f"/v1/traces/{failure['trace_id']}/replay")
    assert replay.status_code == 200
    replayed = replay.json()
    assert replayed["replay_of"] == failure["trace_id"]
    listed = client.get("/v1/redteam").json()["reports"]
    assert listed[0]["id"] == report["id"]
