"""Failure patterns and optimization recommendations from stored executions."""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from agentops.store import TraceStore, duration_ms


def failure_patterns(store: TraceStore, *, limit: int = 500) -> dict[str, Any]:
    traces = store.list_trace_payloads(limit=limit)
    evaluations = store.list_evaluations(limit=limit)
    by_error: Counter[str] = Counter()
    by_tool: Counter[str] = Counter()
    by_agent: Counter[str] = Counter()
    failed_checks: Counter[str] = Counter()
    examples: dict[str, list[str]] = defaultdict(list)

    for trace in traces:
        if trace.get("status") != "error":
            continue
        error_type = str((trace.get("error") or {}).get("type") or "unknown")
        by_error[error_type] += 1
        if len(examples[error_type]) < 5:
            examples[error_type].append(trace["id"])
        agent = str((trace.get("metadata") or {}).get("agent") or trace.get("name") or "unknown")
        by_agent[agent] += 1
        for span in trace.get("spans") or []:
            if span.get("kind") == "tool" and span.get("status") == "error":
                by_tool[str(span.get("name") or "tool")] += 1

    eval_by_trace = {item.get("trace_id"): item for item in evaluations if item.get("trace_id")}
    failed_evals = 0
    for item in evaluations:
        if item.get("passed") is False:
            failed_evals += 1
            for check in item.get("checks") or []:
                if check.get("passed") is False and not check.get("skipped"):
                    failed_checks[str(check.get("name") or check.get("kind") or "check")] += 1

    error_traces = sum(1 for trace in traces if trace.get("status") == "error")
    return {
        "trace_sample_size": len(traces),
        "error_trace_count": error_traces,
        "failed_evaluation_count": failed_evals,
        "by_error_type": _rank(by_error),
        "by_tool": _rank(by_tool),
        "by_agent": _rank(by_agent),
        "failed_checks": _rank(failed_checks),
        "example_trace_ids": dict(examples),
        "note": "Patterns are counted from stored traces and evaluations produced by real executions.",
        "eval_coverage": len(eval_by_trace),
    }


def recommendations(store: TraceStore, *, limit: int = 500) -> dict[str, Any]:
    traces = store.list_trace_payloads(limit=limit)
    items: list[dict[str, Any]] = []
    if not traces:
        return {
            "recommendations": [],
            "note": "No stored traces yet. Recommendations appear after real executions are recorded.",
        }

    latencies = []
    llm_latencies = []
    tool_latencies: dict[str, list[float]] = defaultdict(list)
    costs = []
    estimated_only = 0
    provider_reported = 0
    error_count = 0
    repeated_errors: Counter[str] = Counter()

    for trace in traces:
        duration = duration_ms(trace.get("started_at"), trace.get("ended_at"))
        if duration is not None:
            latencies.append(duration)
        if trace.get("status") == "error":
            error_count += 1
            repeated_errors[str((trace.get("error") or {}).get("type") or "unknown")] += 1
        trace_cost = 0.0
        saw_cost = False
        for span in trace.get("spans") or []:
            span_ms = duration_ms(span.get("started_at"), span.get("ended_at"))
            if span.get("kind") == "llm" and span_ms is not None:
                llm_latencies.append(span_ms)
            if span.get("kind") == "tool" and span_ms is not None:
                tool_latencies[str(span.get("name") or "tool")].append(span_ms)
            metadata = span.get("metadata") or {}
            source = metadata.get("cost_source")
            value = metadata.get("cost_usd")
            if value is None:
                value = metadata.get("provider_cost_usd")
                if value is not None:
                    source = "provider"
            if value is None:
                value = metadata.get("estimated_cost_usd")
                if value is not None:
                    source = source or "estimate"
            if value is not None:
                saw_cost = True
                trace_cost += float(value)
                if source == "provider":
                    provider_reported += 1
                elif source == "estimate":
                    estimated_only += 1
        if saw_cost:
            costs.append(trace_cost)

    if latencies:
        p95 = _percentile(latencies, 95)
        median = _percentile(latencies, 50)
        if p95 > max(median * 3, 250):
            items.append(
                {
                    "kind": "latency",
                    "severity": "medium",
                    "title": "Tail latency is much higher than the median",
                    "detail": (
                        f"Across {len(latencies)} stored traces, median latency is {median:.1f} ms "
                        f"and p95 is {p95:.1f} ms. Inspect the slowest traces rather than the average."
                    ),
                    "evidence": {"median_ms": median, "p95_ms": p95, "sample_size": len(latencies)},
                }
            )

    if llm_latencies and latencies:
        llm_share = (sum(llm_latencies) / max(sum(latencies), 1.0)) * 100
        if llm_share >= 50:
            items.append(
                {
                    "kind": "latency",
                    "severity": "medium",
                    "title": "Model calls dominate recorded latency",
                    "detail": (
                        f"LLM spans account for {llm_share:.1f}% of sampled trace time. "
                        "Cache repeated prompts or shorten tool-loop turns if quality allows."
                    ),
                    "evidence": {"llm_span_count": len(llm_latencies), "llm_latency_share_pct": round(llm_share, 2)},
                }
            )

    for tool_name, values in tool_latencies.items():
        if len(values) < 2:
            continue
        tool_p95 = _percentile(values, 95)
        if tool_p95 >= 300:
            items.append(
                {
                    "kind": "latency",
                    "severity": "medium",
                    "title": f"Tool {tool_name} is a latency hotspot",
                    "detail": (
                        f"{tool_name} p95 latency is {tool_p95:.1f} ms across {len(values)} recorded calls."
                    ),
                    "evidence": {"tool": tool_name, "p95_ms": tool_p95, "calls": len(values)},
                    "trace_hint": "Open a slow trace and inspect the tool span input and output.",
                }
            )

    if costs:
        total = sum(costs)
        expensive = max(costs)
        items.append(
            {
                "kind": "cost",
                "severity": "low",
                "title": "Recorded request cost from stored traces",
                "detail": (
                    f"{len(costs)} traces recorded a cost. Total ${total:.6f}. "
                    f"The most expensive sampled trace cost ${expensive:.6f}."
                ),
                "evidence": {
                    "trace_count_with_cost": len(costs),
                    "total_cost_usd": round(total, 10),
                    "max_cost_usd": round(expensive, 10),
                    "provider_reported_spans": provider_reported,
                    "estimated_spans": estimated_only,
                },
            }
        )
        if estimated_only and not provider_reported:
            items.append(
                {
                    "kind": "cost",
                    "severity": "low",
                    "title": "Costs are estimated from list prices",
                    "detail": (
                        "No provider-reported cost_in_usd_ticks were stored. "
                        "Estimates use the verified catalog and can differ from the billed amount."
                    ),
                    "evidence": {"estimated_spans": estimated_only},
                }
            )

    if traces and error_count / len(traces) >= 0.2:
        top_error, top_count = repeated_errors.most_common(1)[0]
        items.append(
            {
                "kind": "reliability",
                "severity": "high",
                "title": "A large share of stored traces failed",
                "detail": (
                    f"{error_count} of {len(traces)} sampled traces ended in error. "
                    f"The most common error type is {top_error} ({top_count})."
                ),
                "evidence": {
                    "error_count": error_count,
                    "sample_size": len(traces),
                    "top_error": top_error,
                    "top_error_count": top_count,
                },
            }
        )

    return {
        "recommendations": items,
        "sample_size": len(traces),
        "note": "Recommendations are derived from stored traces. They are not generated from fabricated metrics.",
    }


def _rank(counter: Counter[str]) -> list[dict[str, Any]]:
    return [{"key": key, "count": count} for key, count in counter.most_common(12)]


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(ordered[0], 3)
    rank = (pct / 100) * (len(ordered) - 1)
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    weight = rank - low
    return round(ordered[low] * (1 - weight) + ordered[high] * weight, 3)
