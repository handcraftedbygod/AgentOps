from agentops.client import AgentOps


def test_nested_spans_and_tool_calls(ops: AgentOps) -> None:
    @ops.tool
    def lookup(city: str) -> str:
        return f"{city}-ok"

    @ops.trace(name="planner", metadata={"case": "nested"})
    def plan(city: str) -> str:
        ops.set_metadata(city=city)
        with ops.span("retrieve"):
            value = lookup(city)
            with ops.span("normalize"):
                return value.upper()

    result = plan("tallinn")
    assert result == "TALLINN-OK"
    trace = ops.last_trace
    assert trace is not None
    assert trace.status == "ok"
    assert trace.metadata["case"] == "nested"
    assert trace.metadata["city"] == "tallinn"
    names = [(span.name, span.kind, span.parent_id) for span in trace.spans]
    assert names[0][0] == "planner"
    by_name = {span.name: span for span in trace.spans}
    root = by_name["planner"]
    retrieve = by_name["retrieve"]
    lookup_span = by_name["lookup"]
    normalize = by_name["normalize"]
    assert retrieve.parent_id == root.id
    assert lookup_span.parent_id == retrieve.id
    assert lookup_span.kind == "tool"
    assert lookup_span.input == {"city": "tallinn"}
    assert lookup_span.output == "tallinn-ok"
    assert normalize.parent_id == retrieve.id
    stored = ops.memory.get(trace.id)
    assert stored is not None
    assert len(stored.spans) == 4


def test_inner_traced_function_nests_under_outer_trace(ops: AgentOps) -> None:
    @ops.trace(name="inner")
    def inner(value: int) -> int:
        return value + 1

    @ops.trace(name="outer")
    def outer() -> int:
        return inner(2)

    assert outer() == 3
    trace = ops.last_trace
    assert trace is not None
    assert trace.name == "outer"
    by_name = {span.name: span for span in trace.spans}
    assert by_name["inner"].parent_id == by_name["outer"].id
    assert by_name["inner"].kind == "function"
