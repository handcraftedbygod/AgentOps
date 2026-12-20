import pytest

from agentops.client import AgentOps


def test_failed_execution_records_error_and_keeps_trace(ops: AgentOps) -> None:
    @ops.tool
    def explode() -> None:
        raise ValueError("tool failed")

    @ops.trace(name="failing-agent")
    def run() -> None:
        with ops.span("work"):
            explode()

    with pytest.raises(ValueError, match="tool failed"):
        run()

    trace = ops.last_trace
    assert trace is not None
    assert trace.status == "error"
    assert trace.error is not None
    assert trace.error["type"] == "ValueError"
    assert "tool failed" in trace.error["message"]
    by_name = {span.name: span for span in trace.spans}
    assert by_name["failing-agent"].status == "error"
    assert by_name["work"].status == "error"
    assert by_name["explode"].status == "error"
    assert by_name["explode"].kind == "tool"
    stored = ops.memory.get(trace.id)
    assert stored is not None
    assert stored.status == "error"


def test_trace_records_custom_metadata_on_failure(ops: AgentOps) -> None:
    @ops.trace(name="meta-fail", metadata={"run": "demo"})
    def run() -> None:
        ops.set_metadata(step="boom")
        raise RuntimeError("nope")

    with pytest.raises(RuntimeError):
        run()

    trace = ops.last_trace
    assert trace is not None
    assert trace.metadata["run"] == "demo"
    assert trace.metadata["step"] == "boom"
