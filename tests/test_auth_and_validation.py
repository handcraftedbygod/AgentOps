from pathlib import Path

from fastapi.testclient import TestClient

from agentops.cli import main
from agentops.server import create_app


def test_loopback_api_stays_open_without_token(tmp_path: Path) -> None:
    client = TestClient(create_app(tmp_path / "open.db"))
    assert client.get("/v1/overview").status_code == 200


def test_token_protects_v1_routes(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("AGENTOPS_API_TOKEN", "secret-token")
    client = TestClient(create_app(tmp_path / "auth.db"))
    denied = client.get("/v1/overview")
    assert denied.status_code == 401
    allowed = client.get("/v1/overview", headers={"Authorization": "Bearer secret-token"})
    assert allowed.status_code == 200
    health = client.get("/health")
    assert health.status_code == 200


def test_invalid_trace_id_is_rejected(tmp_path: Path) -> None:
    client = TestClient(create_app(tmp_path / "ids.db"))
    response = client.post(
        "/v1/traces",
        json={
            "id": 'x" onclick="alert(1)',
            "name": "bad",
            "started_at": "2026-01-01T00:00:00+00:00",
            "status": "ok",
            "spans": [],
        },
    )
    assert response.status_code == 422


def test_limit_bounds_and_missing_resources(tmp_path: Path) -> None:
    client = TestClient(create_app(tmp_path / "limits.db"))
    assert client.get("/v1/traces?limit=0").status_code == 422
    assert client.get("/v1/traces?limit=501").status_code == 422
    assert client.get("/v1/traces/missing-trace-id").status_code == 404
    assert client.get("/v1/evaluations/missing-eval").status_code == 404
    assert client.post("/v1/stress/not_a_scenario").status_code == 404
    assert client.post("/v1/traces/missing-trace-id/replay").status_code == 404
    assert client.post("/v1/traces", json={}).status_code == 422


def test_non_loopback_serve_requires_token(capsys) -> None:
    code = main(["serve", "--host", "0.0.0.0", "--port", "8799"])
    captured = capsys.readouterr()
    assert code == 2
    assert "AGENTOPS_API_TOKEN" in captured.err
