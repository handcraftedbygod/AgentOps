"""Stress scenarios that inject real failures into agent executions.

Each scenario runs the local demo agent, or the Grok credential check, and
stores the resulting trace. Replay uses the same question and the same
injected scenario.
"""

from __future__ import annotations

import time
from typing import Any

from agentops.client import AgentOps
from agentops.credentials import require_api_key, without_api_keys
from agentops.demo_agent import DEFAULT_QUESTION, DEMO_FACTS
from agentops.eval import ExactMatch, RuleCheck, StructuredOutput, evaluate
from agentops.errors import MissingCredentialsError
from agentops.export import Exporter

SCENARIOS = ("malformed_tool", "slow_tool", "missing_key")
SLOW_TOOL_SECONDS = 0.35


def run_stress(
    scenario: str,
    *,
    question: str = DEFAULT_QUESTION,
    endpoint: str | None = None,
    export: bool = True,
    exporter: Exporter | None = None,
    replay_of: str | None = None,
) -> dict[str, Any]:
    if scenario not in SCENARIOS:
        raise ValueError(f"Unknown stress scenario {scenario!r}. Use one of: {', '.join(SCENARIOS)}")
    if scenario == "malformed_tool":
        return _run_tool_scenario(
            scenario,
            question=question,
            endpoint=endpoint,
            export=export,
            exporter=exporter,
            replay_of=replay_of,
            malformed=True,
            delay_s=0.0,
        )
    if scenario == "slow_tool":
        return _run_tool_scenario(
            scenario,
            question=question,
            endpoint=endpoint,
            export=export,
            exporter=exporter,
            replay_of=replay_of,
            malformed=False,
            delay_s=SLOW_TOOL_SECONDS,
        )
    return _run_missing_key(
        question=question,
        endpoint=endpoint,
        export=export,
        exporter=exporter,
        replay_of=replay_of,
    )


def replay_trace(
    trace: dict[str, Any],
    *,
    endpoint: str | None = None,
    export: bool = True,
    exporter: Exporter | None = None,
) -> dict[str, Any]:
    """Re-run a stored trace with the same question and injected scenario."""
    metadata = trace.get("metadata") or {}
    question = _question_from_trace(trace)
    scenario = metadata.get("stress_scenario")
    if scenario:
        result = run_stress(
            str(scenario),
            question=question,
            endpoint=endpoint,
            export=export,
            exporter=exporter,
            replay_of=trace["id"],
        )
        result["replay_of"] = trace["id"]
        result["replay_input"] = {"question": question, "stress_scenario": scenario}
        return result
    from agentops.credentials import credentials_available
    from agentops.demo_agent import run_grok_demo, run_local_demo

    agent = str(metadata.get("agent") or "")
    mode = str(metadata.get("mode") or "")
    if agent == "demo-grok" or mode == "grok" or trace.get("name") == "grok-demo-agent":
        if not credentials_available():
            result = run_stress(
                "missing_key",
                question=question,
                endpoint=endpoint,
                export=export,
                exporter=exporter,
                replay_of=trace["id"],
            )
            result["replay_of"] = trace["id"]
            result["replay_input"] = {"question": question, "stress_scenario": None, "agent": "demo-grok"}
            result["replay_note"] = (
                "Original trace was a Grok run. Replay recorded a missing-key failure because no API key is present."
            )
            return result
        result = run_grok_demo(
            endpoint=endpoint,
            question=question,
            export=export,
            exporter=exporter,
        )
        if result.get("trace") and isinstance(result["trace"].get("metadata"), dict):
            result["trace"]["metadata"]["replay_of"] = trace["id"]
        result["replay_of"] = trace["id"]
        result["replay_input"] = {"question": question, "stress_scenario": None, "agent": "demo-grok"}
        return result

    result = run_local_demo(
        endpoint=endpoint,
        question=question,
        export=export,
        exporter=exporter,
        extra_metadata={"replay_of": trace["id"]},
        prompt_version=str(metadata.get("prompt_version") or "prompt-v1"),
        catch_errors=True,
    )
    result["replay_of"] = trace["id"]
    result["replay_input"] = {"question": question, "stress_scenario": None}
    return result


def _run_tool_scenario(
    scenario: str,
    *,
    question: str,
    endpoint: str | None,
    export: bool,
    exporter: Exporter | None,
    replay_of: str | None,
    malformed: bool,
    delay_s: float,
) -> dict[str, Any]:
    metadata = {
        "agent": "stress-local",
        "dataset": "demo-data",
        "stress_scenario": scenario,
        "demo_data": True,
        "injected_failure": True,
    }
    if replay_of:
        metadata["replay_of"] = replay_of
    ops = AgentOps(
        endpoint=endpoint,
        export=export,
        exporter=exporter,
        default_metadata=metadata,
    )

    @ops.tool
    def lookup_fact(user_question: str) -> Any:
        if delay_s:
            time.sleep(delay_s)
        key = user_question.strip().rstrip("?").lower()
        if key.startswith("what is the "):
            key = key[len("what is the ") :]
        answer = DEMO_FACTS.get(key)
        if answer is None:
            raise KeyError(f"No demo fact for {user_question!r}")
        payload = {
            "question": user_question,
            "answer": answer,
            "source": "demo-data",
        }
        if malformed:
            # Injected failure: the tool returns a string instead of the expected object.
            return f"MALFORMED:{payload['answer']}"
        return payload

    error: dict[str, Any] | None = None
    output: Any = None

    @ops.trace(name=f"stress-{scenario}", metadata={"mode": "stress"})
    def run(user_question: str) -> dict[str, str]:
        ops.set_metadata(question=user_question)
        fact = lookup_fact(user_question)
        if not isinstance(fact, dict) or "answer" not in fact:
            raise TypeError(
                "Tool lookup_fact returned a malformed response; expected an object with an answer field"
            )
        return {
            "answer": fact["answer"],
            "source": fact["source"],
            "question": fact["question"],
        }

    try:
        output = run(question)
    except Exception as exc:
        error = {"type": type(exc).__name__, "message": str(exc)}

    trace = ops.last_trace
    from agentops.demo_agent import expected_city

    city = expected_city(question)
    checks = [
        StructuredOutput(["answer", "source", "question"], types={"answer": str}),
        RuleCheck(lambda value: isinstance(value, dict) and bool(value.get("answer")), name="non_empty_answer"),
    ]
    expected: dict[str, Any]
    if city is None:
        expected = {"known_city": None, "question": question}
        checks.insert(
            0,
            RuleCheck(
                lambda value: isinstance(value, dict) and bool(value.get("error")),
                name="unknown_question_records_error",
            ),
        )
    else:
        expected = {"answer": city}
        checks.insert(0, ExactMatch({"answer": city, "source": "demo-data", "question": question}))
    evaluation = evaluate(
        output if output is not None else {"error": error},
        checks,
        expected=expected,
        trace_id=trace.id if trace is not None else None,
    )
    return {
        "scenario": scenario,
        "question": question,
        "output": output,
        "error": error,
        "trace": None if trace is None else trace.to_dict(),
        "trace_id": None if trace is None else trace.id,
        "evaluation": evaluation.to_dict(),
        "export_error": ops.last_export_error,
        "replay_of": replay_of,
    }


def _run_missing_key(
    *,
    question: str,
    endpoint: str | None,
    export: bool,
    exporter: Exporter | None,
    replay_of: str | None,
) -> dict[str, Any]:
    metadata = {
        "agent": "stress-grok",
        "dataset": "demo-data",
        "stress_scenario": "missing_key",
        "demo_data": True,
        "injected_failure": True,
        "injected_missing_key": True,
    }
    if replay_of:
        metadata["replay_of"] = replay_of
    ops = AgentOps(
        endpoint=endpoint,
        export=export,
        exporter=exporter,
        default_metadata=metadata,
    )
    error: dict[str, Any] | None = None
    with without_api_keys():
        try:
            with ops.start_trace("stress-missing-key", metadata={"mode": "stress"}, input={"question": question}):
                ops.set_metadata(question=question)
                require_api_key()
        except MissingCredentialsError as exc:
            error = {"type": type(exc).__name__, "message": str(exc)}
    trace = ops.last_trace
    evaluation = evaluate(
        {"error": error},
        [
            RuleCheck(lambda value: False, name="grok_call_succeeded", detail="Grok call did not run"),
            RuleCheck(
                lambda value: isinstance(value, dict) and (value.get("error") or {}).get("type") == "MissingCredentialsError",
                name="missing_key_recorded",
            ),
        ],
        trace_id=trace.id if trace is not None else None,
    )
    return {
        "scenario": "missing_key",
        "question": question,
        "output": None,
        "error": error,
        "trace": None if trace is None else trace.to_dict(),
        "trace_id": None if trace is None else trace.id,
        "evaluation": evaluation.to_dict(),
        "export_error": ops.last_export_error,
        "replay_of": replay_of,
    }


def _question_from_trace(trace: dict[str, Any]) -> str:
    metadata = trace.get("metadata") or {}
    if isinstance(metadata.get("question"), str):
        return metadata["question"]
    raw_input = trace.get("input")
    if isinstance(raw_input, dict) and isinstance(raw_input.get("question"), str):
        return raw_input["question"]
    if isinstance(raw_input, dict) and isinstance(raw_input.get("user_question"), str):
        return raw_input["user_question"]
    return DEFAULT_QUESTION
