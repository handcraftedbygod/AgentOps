import threading

import pytest

from agentops.client import AgentOps
from agentops.errors import TraceExportError
from agentops.export import MemoryExporter


def test_standalone_tool_failure_marks_trace_error(ops: AgentOps) -> None:
    @ops.tool
    def explode() -> None:
        raise ValueError("tool failed")

    with pytest.raises(ValueError, match="tool failed"):
        explode()
    trace = ops.last_trace
    assert trace is not None
    assert trace.status == "error"
    assert trace.error is not None
    assert trace.error["type"] == "ValueError"


def test_export_failure_does_not_mask_user_exception() -> None:
    class Boom:
        def export(self, trace) -> None:
            raise TraceExportError("export failed")

    ops = AgentOps(exporter=Boom(), export=True)

    @ops.trace(name="fail-then-export")
    def run() -> None:
        raise ValueError("user error")

    with pytest.raises(ValueError, match="user error"):
        run()
    assert ops.last_export_error == "export failed"
    assert ops.last_trace is not None
    assert ops.last_trace.status == "error"


def test_concurrent_traces_keep_context_local_last_trace() -> None:
    memory = MemoryExporter()
    ops = AgentOps(exporter=memory, export=True)
    seen: dict[int, str] = {}

    def work(index: int) -> None:
        @ops.trace(name=f"worker-{index}")
        def run() -> int:
            ops.set_metadata(i=index)
            return index

        run()
        assert ops.last_trace is not None
        seen[index] = ops.last_trace.metadata["i"]

    threads = [threading.Thread(target=work, args=(i,)) for i in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert seen == {0: 0, 1: 1, 2: 2, 3: 3, 4: 4}
    assert len(memory.traces) == 5


def test_span_without_trace_raises(ops: AgentOps) -> None:
    with pytest.raises(RuntimeError, match="active trace"):
        with ops.span("orphan"):
            pass
