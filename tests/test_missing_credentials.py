import pytest

from agentops.cli import main
from agentops.credentials import get_api_key, require_api_key
from agentops.demo_agent import run_grok_demo
from agentops.errors import MissingCredentialsError
from agentops.grok import GrokClient


def test_require_api_key_fails_when_missing() -> None:
    assert get_api_key() is None
    with pytest.raises(MissingCredentialsError, match="GROK_API_KEY or XAI_API_KEY"):
        require_api_key()


def test_grok_client_fails_clearly_without_key() -> None:
    client = GrokClient()
    with pytest.raises(MissingCredentialsError, match="Missing Grok API key"):
        client.complete("hello")


def test_grok_demo_fails_clearly_without_key() -> None:
    with pytest.raises(MissingCredentialsError, match="local demo still runs"):
        run_grok_demo(export=False)


def test_grok_demo_cli_exits_nonzero_without_key(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["grok-demo"])
    captured = capsys.readouterr()
    assert code == 2
    assert "Missing Grok API key" in captured.err
    assert "GROK_API_KEY or XAI_API_KEY" in captured.err


def test_xai_key_takes_precedence(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROK_API_KEY", "grok-key")
    monkeypatch.setenv("XAI_API_KEY", "xai-key")
    assert get_api_key() == "xai-key"
