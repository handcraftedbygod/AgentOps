from pathlib import Path


def test_docker_setup_files_exist() -> None:
    root = Path(__file__).resolve().parents[1]
    dockerfile = (root / "Dockerfile").read_text()
    compose = (root / "docker-compose.yml").read_text()
    assert "agentops" in dockerfile
    assert "8765" in dockerfile
    assert "AGENTOPS_DB" in dockerfile
    assert "8765:8765" in compose
    assert "127.0.0.1:8765:8765" in compose
    assert "GROK_API_KEY" in compose
    assert "XAI_API_KEY" in compose
    assert "AGENTOPS_API_TOKEN" in compose
