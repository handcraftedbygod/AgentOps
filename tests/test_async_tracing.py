import asyncio

from agentops.client import AgentOps


def test_async_trace_and_tool_record_real_awaited_work(ops: AgentOps) -> None:
    @ops.tool
    async def lookup(question: str) -> str:
        await asyncio.sleep(0.01)
        return "Tallinn"

    @ops.trace(name="async-agent")
    async def run(question: str) -> str:
        async with ops.span("retrieve"):
            return await lookup(question)

    result = asyncio.run(run("What is the capital of Estonia?"))
    assert result == "Tallinn"
    trace = ops.last_trace
    assert trace is not None
    assert trace.status == "ok"
    assert trace.output == "Tallinn"
    kinds = {span.kind for span in trace.spans}
    assert "tool" in kinds
    tool = next(span for span in trace.spans if span.kind == "tool")
    assert tool.output == "Tallinn"
    assert tool.ended_at is not None


def test_async_failure_records_error(ops: AgentOps) -> None:
    @ops.trace(name="async-fail")
    async def run() -> None:
        raise RuntimeError("async boom")

    try:
        asyncio.run(run())
    except RuntimeError:
        pass
    else:
        raise AssertionError("expected RuntimeError")
    trace = ops.last_trace
    assert trace is not None
    assert trace.status == "error"
    assert trace.error is not None
    assert trace.error["type"] == "RuntimeError"
