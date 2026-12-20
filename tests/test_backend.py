from pathlib import Path

from fastapi.testclient import TestClient

from agentops.client import AgentOps
from agentops.demo_agent import run_local_demo
from agentops.server import create_app


def test_backend_stores_real_trace(tmp_path: Path) -> None:
    db = tmp_path / "traces.db"
    app = create_app(db)
    client = TestClient(app)
    ops = AgentOps(exporter=_ClientExporter(client), export=True)

    @ops.trace(name="store-me", metadata={"source": "test"})
    def run() -> dict[str, str]:
        with ops.span("child"):
            return {"answer": "Tallinn"}

    run()
    trace = ops.last_trace
    assert trace is not None
    stored = client.get(f"/v1/traces/{trace.id}")
    assert stored.status_code == 200
    payload = stored.json()
    assert payload["id"] == trace.id
    assert payload["status"] == "ok"
    assert payload["metadata"]["source"] == "test"
    assert any(span["name"] == "child" for span in payload["spans"])
    listed = client.get("/v1/traces").json()["traces"]
    assert listed[0]["id"] == trace.id


def test_local_demo_produces_real_trace_without_key() -> None:
    result = run_local_demo(export=False)
    assert result["trace_id"]
    assert result["output"]["answer"] == "Tallinn"
    assert result["output"]["source"] == "demo-data"
    assert result["evaluation"]["passed"] is True
    spans = result["trace"]["spans"]
    kinds = {span["kind"] for span in spans}
    assert "tool" in kinds
    assert "trace" in kinds
    assert result["trace"]["metadata"]["demo_data"] is True


class _ClientExporter:
    def __init__(self, client: TestClient) -> None:
        self.client = client

    def export(self, trace) -> None:
        response = self.client.post("/v1/traces", json=trace.to_dict())
        assert response.status_code == 200
