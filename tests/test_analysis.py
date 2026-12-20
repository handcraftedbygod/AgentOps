from pathlib import Path

from fastapi.testclient import TestClient

from agentops.analysis import analyze_trace, observed_facts
from agentops.server import create_app
from agentops.stress import run_stress


def test_analysis_without_key_writes_facts_only() -> None:
    result = run_stress("malformed_tool", export=False)
    analysis = analyze_trace(result["trace"], evaluation=result["evaluation"])
    assert analysis["hypotheses_status"] == "skipped_no_key"
    assert analysis["hypotheses"] == []
    assert "Grok was not called" in analysis["hypotheses_note"]
    joined = "\n".join(analysis["facts"])
    assert "Trace status is error." in joined
    assert "TypeError" in joined
    assert "malformed_tool" in joined
    assert "demo data" in joined
    assert "Tool call lookup_fact" in joined
    facts = observed_facts(result["trace"], evaluation=result["evaluation"])
    assert facts == analysis["facts"]


def test_analyze_endpoint_stores_facts_without_key(tmp_path: Path) -> None:
    client = TestClient(create_app(tmp_path / "analysis.db"))
    failed = client.post("/v1/stress/missing_key", json={}).json()
    analysis = client.post(f"/v1/traces/{failed['trace_id']}/analyze")
    assert analysis.status_code == 200
    payload = analysis.json()
    assert payload["hypotheses_status"] == "skipped_no_key"
    assert payload["hypotheses"] == []
    stored = client.get(f"/v1/traces/{failed['trace_id']}/analysis")
    assert stored.status_code == 200
    assert stored.json()["trace_id"] == failed["trace_id"]
    assert any("MissingCredentialsError" in fact for fact in payload["facts"])
