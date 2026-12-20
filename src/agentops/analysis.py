"""Failure analysis that keeps observed trace facts separate from hypotheses."""

from __future__ import annotations

import json
from typing import Any

from agentops.credentials import credentials_available
from agentops.errors import GrokAPIError, MissingCredentialsError
from agentops.grok import GrokClient, extract_output_text
from agentops.records import new_id, utc_now
from agentops.store import duration_ms


def analyze_trace(
    trace: dict[str, Any],
    *,
    evaluation: dict[str, Any] | None = None,
    client: GrokClient | None = None,
) -> dict[str, Any]:
    facts = observed_facts(trace, evaluation=evaluation)
    hypotheses: list[str] = []
    hypotheses_status = "skipped_no_key"
    hypotheses_note = (
        "Grok was not called because GROK_API_KEY and XAI_API_KEY are unset. "
        "Only observed trace facts are included."
    )
    if credentials_available():
        try:
            hypotheses = _grok_hypotheses(facts, client=client)
            hypotheses_status = "generated"
            hypotheses_note = "Hypotheses come from Grok and are not observed facts."
        except (GrokAPIError, MissingCredentialsError) as exc:
            hypotheses_status = "error"
            hypotheses_note = f"Grok hypotheses were not generated: {exc}. Observed facts are still included."
            hypotheses = []
    return {
        "id": new_id(),
        "created_at": utc_now(),
        "trace_id": trace["id"],
        "facts": facts,
        "hypotheses": hypotheses,
        "hypotheses_status": hypotheses_status,
        "hypotheses_note": hypotheses_note,
        "evaluation_id": None if evaluation is None else evaluation.get("id"),
    }


def observed_facts(trace: dict[str, Any], *, evaluation: dict[str, Any] | None = None) -> list[str]:
    facts: list[str] = []
    facts.append(f"Trace {trace['id']} is named {trace.get('name')}.")
    facts.append(f"Trace status is {trace.get('status')}.")
    duration = duration_ms(trace.get("started_at"), trace.get("ended_at"))
    if duration is not None:
        facts.append(f"Trace latency is {duration} ms.")
    metadata = trace.get("metadata") or {}
    if metadata:
        facts.append(f"Trace metadata: {json.dumps(metadata, sort_keys=True)}")
    if metadata.get("demo_data") or metadata.get("dataset") == "demo-data":
        facts.append("This run used demo data. The lookup table is labeled demo data.")
    if metadata.get("stress_scenario"):
        facts.append(f"Stress scenario recorded on the trace: {metadata['stress_scenario']}.")
    if metadata.get("replay_of"):
        facts.append(f"This trace is a replay of {metadata['replay_of']}.")
    if trace.get("input") is not None:
        facts.append(f"Trace input: {json.dumps(trace.get('input'), default=str)}")
    if trace.get("output") is not None:
        facts.append(f"Trace output: {json.dumps(trace.get('output'), default=str)}")
    error = trace.get("error")
    if error:
        facts.append(f"Trace error {error.get('type')}: {error.get('message')}")
    spans = trace.get("spans") or []
    facts.append(f"The trace contains {len(spans)} spans.")
    token_total = 0
    saw_tokens = False
    for span in spans:
        span_duration = _span_duration_ms(span)
        latency = "unknown" if span_duration is None else f"{span_duration} ms"
        facts.append(
            f"Span {span.get('kind')}:{span.get('name')} status={span.get('status')} latency={latency}."
        )
        if span.get("kind") == "tool":
            facts.append(
                f"Tool call {span.get('name')} input={json.dumps(span.get('input'), default=str)} "
                f"output={json.dumps(span.get('output'), default=str)}"
            )
        if span.get("error"):
            span_error = span["error"]
            facts.append(
                f"Span {span.get('name')} error {span_error.get('type')}: {span_error.get('message')}"
            )
        usage = _usage_from_span(span)
        if usage:
            saw_tokens = True
            input_tokens = int(usage.get("input_tokens") or usage.get("prompt_tokens") or 0)
            output_tokens = int(usage.get("output_tokens") or usage.get("completion_tokens") or 0)
            token_total += input_tokens + output_tokens
            facts.append(
                f"Span {span.get('name')} recorded tokens input={input_tokens} output={output_tokens}."
            )
        metadata = span.get("metadata") or {}
        if metadata.get("provider_cost_usd") is not None:
            facts.append(
                f"Span {span.get('name')} provider-reported cost is ${metadata['provider_cost_usd']}."
            )
        elif metadata.get("estimated_cost_usd") is not None:
            facts.append(
                f"Span {span.get('name')} estimated cost is ${metadata['estimated_cost_usd']} from catalog list prices."
            )
    if saw_tokens:
        facts.append(f"Recorded token total across spans is {token_total}.")
    else:
        facts.append("No token usage was recorded on this trace.")
    if evaluation:
        facts.append(
            f"Evaluation {evaluation.get('id')} score={evaluation.get('score')} passed={evaluation.get('passed')}."
        )
        for check in evaluation.get("checks") or []:
            flag = "skipped" if check.get("skipped") else ("passed" if check.get("passed") else "failed")
            facts.append(f"Check {check.get('name')} {flag}: {check.get('detail')}")
    return facts


def _grok_hypotheses(facts: list[str], *, client: GrokClient | None) -> list[str]:
    grok = client or GrokClient()
    prompt = (
        "You are analyzing an agent trace. The following lines are observed facts. "
        "Do not add new facts. Return JSON only: {\"hypotheses\": [\"...\"]}. "
        "Each hypothesis must be labeled as a hypothesis and must stay distinct from the facts.\n"
        + "\n".join(facts)
    )
    response = grok.complete(prompt)
    text = extract_output_text(response)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end == -1:
            return [f"Hypothesis: Grok returned non-JSON text: {text}"]
        try:
            data = json.loads(text[start : end + 1])
        except json.JSONDecodeError:
            return [f"Hypothesis: Grok returned non-JSON text: {text}"]
    items = data.get("hypotheses") if isinstance(data, dict) else None
    if not isinstance(items, list):
        return ["Hypothesis: Grok did not return a hypotheses list."]
    cleaned = []
    for item in items:
        text_item = str(item).strip()
        if not text_item:
            continue
        if not text_item.lower().startswith("hypothesis"):
            text_item = f"Hypothesis: {text_item}"
        cleaned.append(text_item)
    return cleaned


def _span_duration_ms(span: dict[str, Any]) -> float | None:
    return duration_ms(span.get("started_at"), span.get("ended_at"))


def _usage_from_span(span: dict[str, Any]) -> dict[str, Any] | None:
    metadata = span.get("metadata") or {}
    if isinstance(metadata.get("usage"), dict) and metadata["usage"]:
        return metadata["usage"]
    output = span.get("output")
    if isinstance(output, dict) and isinstance(output.get("usage"), dict) and output["usage"]:
        return output["usage"]
    return None
