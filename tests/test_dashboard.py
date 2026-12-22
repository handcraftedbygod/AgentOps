from pathlib import Path

from fastapi.testclient import TestClient

from agentops.server import create_app


def test_dashboard_reads_real_backend_data(tmp_path: Path) -> None:
    client = TestClient(create_app(tmp_path / "traces.db"))
    home = client.get("/")
    assert home.status_code == 200
    assert "AgentOps" in home.text
    assert "Real traces from real executions" in home.text
    assert "Benchmark" in home.text
    assert "Red team" in home.text
    assert "Datasets" in home.text
    assert "Insights" in home.text

    empty = client.get("/v1/overview").json()
    assert empty["trace_count"] == 0
    assert empty["evaluation_count"] == 0

    demo = client.post("/v1/demo", json={"question": "What is the capital of Estonia?"})
    assert demo.status_code == 200
    payload = demo.json()
    trace_id = payload["trace_id"]
    assert payload["output"]["answer"] == "Tallinn"
    assert payload["trace"]["metadata"]["demo_data"] is True

    overview = client.get("/v1/overview").json()
    assert overview["trace_count"] == 1
    assert overview["evaluation_count"] == 1
    assert overview["recent_traces"][0]["id"] == trace_id

    traces = client.get("/v1/traces").json()["traces"]
    assert traces[0]["id"] == trace_id
    stored = client.get(f"/v1/traces/{trace_id}").json()
    kinds = {span["kind"] for span in stored["spans"]}
    assert "tool" in kinds
    assert stored["evaluations"]
    assert stored["duration_ms"] is not None
    assert all(span.get("duration_ms") is not None for span in stored["spans"])

    evaluations = client.get("/v1/evaluations").json()["evaluations"]
    assert evaluations[0]["trace_id"] == trace_id
    detail = client.get(f"/v1/evaluations/{evaluations[0]['id']}")
    assert detail.status_code == 200
    css = client.get("/static/app.css")
    js = client.get("/static/app.js")
    assert css.status_code == 200
    assert js.status_code == 200
    assert "timeline" in js.text
    assert "Waterfall" in js.text
    insights = client.get("/v1/insights")
    assert insights.status_code == 200
    datasets = client.get("/v1/datasets")
    assert datasets.status_code == 200
