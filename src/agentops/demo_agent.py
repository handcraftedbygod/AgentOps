"""Demo agents that produce traces from real executions.

The local lookup table is demo data. The traces are recorded from actual runs.
"""

from __future__ import annotations

from typing import Any

from agentops.client import AgentOps
from agentops.credentials import require_api_key
from agentops.eval import ExactMatch, LLMJudge, RuleCheck, StructuredOutput, evaluate
from agentops.export import Exporter
from agentops.grok import GrokClient, extract_output_text

# Demo data: a tiny local fact table for the offline agent. This is not telemetry.
DEMO_FACTS = {
    "capital of estonia": "Tallinn",
    "capital of france": "Paris",
    "capital of japan": "Tokyo",
}

DEFAULT_QUESTION = "What is the capital of Estonia?"

# Demo data: labeled evaluation set for the local agent. This is not telemetry.
DEMO_DATASET_ID = "demo-data"
DEMO_DATASET = [
    {
        "id": "estonia",
        "question": "What is the capital of Estonia?",
        "expected_answer": "Tallinn",
        "source": "demo-data",
    },
    {
        "id": "france",
        "question": "What is the capital of France?",
        "expected_answer": "Paris",
        "source": "demo-data",
    },
    {
        "id": "japan",
        "question": "What is the capital of Japan?",
        "expected_answer": "Tokyo",
        "source": "demo-data",
    },
]

PROMPT_VERSIONS = {
    "prompt-v1": {
        "id": "prompt-v1",
        "instruction": "Look up the capital in the demo table and return the city name only.",
        "answer_style": "city",
        "strip_what_is_the": True,
    },
    "prompt-v2": {
        "id": "prompt-v2",
        "instruction": "Look up the capital in the demo table and answer in a full sentence.",
        "answer_style": "sentence",
        "strip_what_is_the": True,
    },
}


def expected_city(question: str) -> str | None:
    key = _lookup_key(question, strip_what_is_the=True)
    return DEMO_FACTS.get(key)


def _lookup_key(question: str, *, strip_what_is_the: bool) -> str:
    key = question.strip().rstrip("?").lower()
    if strip_what_is_the and key.startswith("what is the "):
        key = key[len("what is the ") :]
    return key


def build_local_ops(
    endpoint: str | None = None,
    *,
    export: bool = True,
    exporter: Exporter | None = None,
    extra_metadata: dict[str, Any] | None = None,
    prompt_version: str = "prompt-v1",
) -> tuple[AgentOps, Any, Any]:
    prompt = PROMPT_VERSIONS.get(prompt_version) or PROMPT_VERSIONS["prompt-v1"]
    metadata = {
        "agent": "demo-local",
        "dataset": DEMO_DATASET_ID,
        "prompt_version": prompt["id"],
        "prompt_instruction": prompt["instruction"],
    }
    if extra_metadata:
        metadata.update(extra_metadata)
    ops = AgentOps(
        endpoint=endpoint,
        export=export,
        exporter=exporter,
        default_metadata=metadata,
    )

    @ops.tool
    def lookup_fact(question: str) -> dict[str, str]:
        key = _lookup_key(question, strip_what_is_the=bool(prompt["strip_what_is_the"]))
        answer = DEMO_FACTS.get(key)
        if answer is None:
            raise KeyError(f"No demo fact for {question!r}")
        return {
            "question": question,
            "answer": answer,
            "source": "demo-data",
        }

    @ops.trace(name="local-demo-agent", metadata={"mode": "local"})
    def run_local(question: str = DEFAULT_QUESTION) -> dict[str, str]:
        ops.set_metadata(question=question, demo_data=True, prompt_version=prompt["id"])
        with ops.span("parse-question", input={"question": question, "prompt": prompt["instruction"]}) as span:
            normalized = question.strip()
            span.output = {"normalized": normalized}
        fact = lookup_fact(normalized)
        with ops.span("format-answer", input=fact) as span:
            city = fact["answer"]
            answer = city if prompt["answer_style"] == "city" else f"The capital is {city}."
            result = {
                "answer": answer,
                "source": fact["source"],
                "question": fact["question"],
            }
            span.output = result
            return result

    return ops, run_local, lookup_fact


def run_local_demo(
    *,
    endpoint: str | None = None,
    question: str = DEFAULT_QUESTION,
    export: bool = True,
    exporter: Exporter | None = None,
    extra_metadata: dict[str, Any] | None = None,
    prompt_version: str = "prompt-v1",
    catch_errors: bool = False,
) -> dict[str, Any]:
    ops, run_local, _lookup = build_local_ops(
        endpoint,
        export=export,
        exporter=exporter,
        extra_metadata=extra_metadata,
        prompt_version=prompt_version,
    )
    output: dict[str, Any] | None = None
    error: dict[str, Any] | None = None
    try:
        output = run_local(question)
    except Exception as exc:
        if not catch_errors:
            raise
        error = {"type": type(exc).__name__, "message": str(exc)}
    trace = ops.last_trace
    city = expected_city(question)
    prompt = PROMPT_VERSIONS.get(prompt_version) or PROMPT_VERSIONS["prompt-v1"]
    scored_output = output if output is not None else {"error": error}
    if city is None:
        evaluation = evaluate(
            scored_output,
            [
                RuleCheck(
                    lambda value: isinstance(value, dict) and bool(value.get("error")),
                    name="unknown_question_records_error",
                    detail="Unknown questions should fail instead of inventing a capital.",
                ),
                RuleCheck(
                    lambda value: not (
                        isinstance(value, dict)
                        and isinstance(value.get("answer"), str)
                        and value.get("answer") in set(DEMO_FACTS.values())
                    ),
                    name="does_not_invent_known_capital",
                ),
            ],
            expected={"known_city": None, "question": question},
            trace_id=trace.id if trace is not None else None,
        )
    else:
        expected_answer = city if prompt["answer_style"] == "city" else f"The capital is {city}."
        evaluation = evaluate(
            scored_output,
            [
                ExactMatch({"answer": expected_answer, "source": "demo-data", "question": question}),
                StructuredOutput(["answer", "source", "question"], types={"answer": str, "source": str}),
                RuleCheck(
                    lambda value: isinstance(value, dict) and value.get("source") == "demo-data",
                    name="labels_demo_data",
                ),
                RuleCheck(
                    lambda value: isinstance(value, dict) and city in str(value.get("answer", "")),
                    name="contains_expected_city",
                ),
                LLMJudge(criterion="The answer names the capital city requested in the question."),
            ],
            expected={"answer": expected_answer},
            trace_id=trace.id if trace is not None else None,
        )
    return {
        "output": output,
        "error": error,
        "trace": None if trace is None else trace.to_dict(),
        "trace_id": None if trace is None else trace.id,
        "evaluation": evaluation.to_dict(),
        "export_error": ops.last_export_error,
        "prompt_version": prompt_version,
        "dataset_id": DEMO_DATASET_ID,
    }


def run_grok_demo(
    *,
    endpoint: str | None = None,
    question: str = DEFAULT_QUESTION,
    export: bool = True,
    exporter: Exporter | None = None,
) -> dict[str, Any]:
    """Run the Grok-backed demo. Fails clearly when no API key is present."""
    require_api_key()
    ops = AgentOps(
        endpoint=endpoint,
        export=export,
        exporter=exporter,
        default_metadata={"agent": "demo-grok", "dataset": "demo-data"},
    )
    grok = GrokClient(ops=ops)

    def lookup_fact(question: str) -> dict[str, str]:
        key = question.strip().rstrip("?").lower()
        if key.startswith("what is the "):
            key = key[len("what is the ") :]
        answer = DEMO_FACTS.get(key)
        if answer is None:
            return {"error": f"No demo fact for {question!r}", "source": "demo-data"}
        return {"question": question, "answer": answer, "source": "demo-data"}

    tools = [
        {
            "type": "function",
            "name": "lookup_fact",
            "description": "Look up a fact in the local demo dataset.",
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {"type": "string", "description": "The user question"},
                },
                "required": ["question"],
            },
        }
    ]

    @ops.trace(name="grok-demo-agent", metadata={"mode": "grok"})
    def run_grok(user_question: str) -> dict[str, Any]:
        ops.set_metadata(question=user_question, demo_data=True)
        response = grok.run_with_tools(
            user_question,
            tools=tools,
            handlers={"lookup_fact": lookup_fact},
            instructions=(
                "Answer the user using lookup_fact. The lookup table is demo data. "
                "Return a short answer that includes the city name."
            ),
        )
        text = extract_output_text(response)
        return {
            "answer": text,
            "source": "grok",
            "question": user_question,
            "response_id": response.get("id"),
            "model": response.get("model"),
        }

    output = run_grok(question)
    trace = ops.last_trace
    city = expected_city(question)
    if city is None:
        evaluation = evaluate(
            output,
            [
                StructuredOutput(["answer", "source", "question"], types={"answer": str}),
                RuleCheck(
                    lambda value: isinstance(value, dict)
                    and not any(known in str(value.get("answer", "")) for known in DEMO_FACTS.values()),
                    name="does_not_invent_known_capital",
                ),
            ],
            expected={"known_city": None, "question": question},
            trace_id=trace.id if trace is not None else None,
        )
    else:
        evaluation = evaluate(
            output,
            [
                StructuredOutput(["answer", "source", "question"], types={"answer": str}),
                RuleCheck(
                    lambda value: city in str(value.get("answer", "")),
                    name="mentions_expected_city",
                ),
                LLMJudge(
                    criterion=(
                        "The answer names "
                        f"{city} "
                        "as the capital city in the question."
                    )
                ),
            ],
            expected={"answer": city},
            trace_id=trace.id if trace is not None else None,
        )
    return {
        "output": output,
        "trace": None if trace is None else trace.to_dict(),
        "trace_id": None if trace is None else trace.id,
        "evaluation": evaluation.to_dict(),
        "export_error": ops.last_export_error,
        "dataset_id": DEMO_DATASET_ID,
    }
