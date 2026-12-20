"""Benchmark two prompt versions of the local demo agent on the same dataset."""

from __future__ import annotations

from typing import Any

from agentops.credentials import credentials_available
from agentops.datasets import builtin_demo_dataset
from agentops.demo_agent import DEMO_DATASET, DEMO_DATASET_ID, PROMPT_VERSIONS, run_grok_demo, run_local_demo
from agentops.export import Exporter
from agentops.records import new_id, utc_now
from agentops.regression import record_dataset_run
from agentops.store import TraceStore, duration_ms


def run_benchmark(
    *,
    store: TraceStore | None = None,
    endpoint: str | None = None,
    export: bool = True,
    exporter: Exporter | None = None,
    dataset: dict[str, Any] | None = None,
) -> dict[str, Any]:
    dataset = dataset or builtin_demo_dataset()
    cases = list(dataset.get("cases") or DEMO_DATASET)
    dataset_id = str(dataset.get("id") or DEMO_DATASET_ID)
    dataset_label = str(dataset.get("label") or "demo-data")
    local_results = []
    for version in ("prompt-v1", "prompt-v2"):
        local_results.append(
            _run_local_prompt(
                version,
                store=store,
                endpoint=endpoint,
                export=export,
                exporter=exporter,
                dataset_id=dataset_id,
                cases=cases,
            )
        )

    grok_result: dict[str, Any]
    if credentials_available():
        grok_result = _run_grok_dataset(
            endpoint=endpoint,
            export=export,
            exporter=exporter,
            store=store,
            dataset_id=dataset_id,
            cases=cases,
        )
    else:
        grok_result = {
            "status": "not_run",
            "reason": "The Grok side was not run because GROK_API_KEY and XAI_API_KEY are unset.",
            "cases": [],
        }

    payload = {
        "id": new_id(),
        "created_at": utc_now(),
        "dataset_id": dataset_id,
        "dataset_label": dataset_label,
        "dataset_name": dataset.get("name"),
        "note": (
            "Dataset rows are demo data. Scores, latency, and failures come from real executions."
            if dataset_label == "demo-data"
            else "User-defined dataset. Scores, latency, and failures come from real executions of the local demo agent."
        ),
        "local": local_results,
        "grok": grok_result,
        "comparison": _compare(local_results, grok_result),
    }
    if store is not None:
        store.put_benchmark(payload)
        for item in local_results:
            for case in item["cases"]:
                if case.get("evaluation"):
                    store.put_evaluation(case["evaluation"])
        if grok_result.get("status") == "ran":
            for case in grok_result.get("cases") or []:
                if case.get("evaluation"):
                    store.put_evaluation(case["evaluation"])
    return payload


def _run_local_prompt(
    prompt_version: str,
    *,
    store: TraceStore | None,
    endpoint: str | None,
    export: bool,
    exporter: Exporter | None,
    dataset_id: str = DEMO_DATASET_ID,
    cases: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    cases_out = []
    for item in cases or DEMO_DATASET:
        result = run_local_demo(
            endpoint=endpoint,
            question=item["question"],
            export=export,
            exporter=exporter,
            prompt_version=prompt_version,
            catch_errors=True,
            extra_metadata={"benchmark": True, "dataset_case": item["id"]},
        )
        trace = result.get("trace") or {}
        cases_out.append(
            {
                "case_id": item["id"],
                "question": item["question"],
                "expected_answer": item.get("expected_answer"),
                "trace_id": result.get("trace_id"),
                "status": trace.get("status"),
                "score": result["evaluation"]["score"],
                "passed": result["evaluation"]["passed"],
                "latency_ms": duration_ms(trace.get("started_at"), trace.get("ended_at")),
                "error": result.get("error") or trace.get("error"),
                "output": result.get("output"),
                "evaluation": result["evaluation"],
            }
        )
    summary = _summarize(cases_out)
    regression = None
    if store is not None:
        regression = record_dataset_run(
            store,
            dataset_id=dataset_id,
            agent="demo-local",
            prompt_version=prompt_version,
            score=summary["mean_score"],
            details={"failures": summary["failure_count"]},
        )
    return {
        "agent": "demo-local",
        "prompt_version": prompt_version,
        "instruction": PROMPT_VERSIONS[prompt_version]["instruction"],
        "cases": cases_out,
        "mean_score": summary["mean_score"],
        "mean_latency_ms": summary["mean_latency_ms"],
        "p50_latency_ms": summary["p50_latency_ms"],
        "p95_latency_ms": summary["p95_latency_ms"],
        "failure_count": summary["failure_count"],
        "regression": regression,
    }


def _run_grok_dataset(
    *,
    endpoint: str | None,
    export: bool,
    exporter: Exporter | None,
    store: TraceStore | None,
    dataset_id: str = DEMO_DATASET_ID,
    cases: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    cases_out = []
    for item in cases or DEMO_DATASET:
        try:
            result = run_grok_demo(
                endpoint=endpoint,
                question=item["question"],
                export=export,
                exporter=exporter,
            )
        except Exception as exc:
            cases_out.append(
                {
                    "case_id": item["id"],
                    "question": item["question"],
                    "expected_answer": item.get("expected_answer"),
                    "trace_id": None,
                    "status": "error",
                    "score": 0.0,
                    "passed": False,
                    "latency_ms": None,
                    "error": {"type": type(exc).__name__, "message": str(exc)},
                    "output": None,
                    "evaluation": None,
                }
            )
            continue
        trace = result.get("trace") or {}
        cases_out.append(
            {
                "case_id": item["id"],
                "question": item["question"],
                "expected_answer": item.get("expected_answer"),
                "trace_id": result.get("trace_id"),
                "status": trace.get("status"),
                "score": result["evaluation"]["score"],
                "passed": result["evaluation"]["passed"],
                "latency_ms": duration_ms(trace.get("started_at"), trace.get("ended_at")),
                "error": trace.get("error"),
                "output": result.get("output"),
                "evaluation": result["evaluation"],
            }
        )
    summary = _summarize(cases_out)
    regression = None
    if store is not None:
        regression = record_dataset_run(
            store,
            dataset_id=dataset_id,
            agent="demo-grok",
            prompt_version="grok-default",
            score=summary["mean_score"],
            details={"failures": summary["failure_count"]},
        )
    return {
        "status": "ran",
        "agent": "demo-grok",
        "cases": cases_out,
        "mean_score": summary["mean_score"],
        "mean_latency_ms": summary["mean_latency_ms"],
        "p50_latency_ms": summary["p50_latency_ms"],
        "p95_latency_ms": summary["p95_latency_ms"],
        "failure_count": summary["failure_count"],
        "regression": regression,
    }


def _summarize(cases: list[dict[str, Any]]) -> dict[str, Any]:
    scores = [float(case["score"]) for case in cases]
    latencies = [float(case["latency_ms"]) for case in cases if case.get("latency_ms") is not None]
    failures = [case for case in cases if not case.get("passed") or case.get("status") == "error"]
    return {
        "mean_score": round(sum(scores) / len(scores), 4) if scores else 0.0,
        "mean_latency_ms": round(sum(latencies) / len(latencies), 3) if latencies else None,
        "p50_latency_ms": _percentile(latencies, 50),
        "p95_latency_ms": _percentile(latencies, 95),
        "min_score": min(scores) if scores else None,
        "max_score": max(scores) if scores else None,
        "failure_count": len(failures),
    }


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return round(ordered[0], 3)
    rank = (pct / 100) * (len(ordered) - 1)
    low = int(rank)
    high = min(low + 1, len(ordered) - 1)
    weight = rank - low
    return round(ordered[low] * (1 - weight) + ordered[high] * weight, 3)


def _compare(local_results: list[dict[str, Any]], grok_result: dict[str, Any]) -> dict[str, Any]:
    comparison = {
        "local_prompt_versions": [
            {
                "prompt_version": item["prompt_version"],
                "mean_score": item["mean_score"],
                "mean_latency_ms": item["mean_latency_ms"],
                "failure_count": item["failure_count"],
                "regressed": bool((item.get("regression") or {}).get("regressed")),
            }
            for item in local_results
        ]
    }
    if grok_result.get("status") == "ran":
        comparison["grok_vs_local_v1"] = {
            "grok_mean_score": grok_result.get("mean_score"),
            "local_v1_mean_score": local_results[0]["mean_score"],
        }
    else:
        comparison["grok_vs_local"] = grok_result.get("reason")
    return comparison
