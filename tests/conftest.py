import pytest

from agentops.client import AgentOps
from agentops.export import MemoryExporter


@pytest.fixture
def ops() -> AgentOps:
    exporter = MemoryExporter()
    client = AgentOps(exporter=exporter, export=True)
    client.memory = exporter
    return client


@pytest.fixture(autouse=True)
def clear_grok_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GROK_API_KEY", raising=False)
    monkeypatch.delenv("XAI_API_KEY", raising=False)
