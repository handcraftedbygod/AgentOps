"""FastAPI backend that stores traces from real executions and serves the dashboard."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from agentops.analysis import analyze_trace
from agentops.benchmark import run_benchmark
from agentops.demo_agent import DEFAULT_QUESTION, run_local_demo
from agentops.export import StoreExporter
from agentops.redteam import run_redteam
from agentops.store import TraceStore, duration_ms
from agentops.stress import SCENARIOS, replay_trace, run_stress

DEFAULT_DB = Path(os.environ.get("AGENTOPS_DB", ".agentops/traces.db"))
WEB_DIR = Path(__file__).resolve().parent / "web"


class TraceIn(BaseModel):
    id: str
    name: str
    started_at: str
    ended_at: str | None = None
    status: str
    input: Any = None
    output: Any = None
    error: dict[str, Any] | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    spans: list[dict[str, Any]] = Field(default_factory=list)


class EvaluationIn(BaseModel):
    id: str | None = None
    trace_id: str | None = None
    output: Any = None
    expected: Any = None
    checks: list[dict[str, Any]] = Field(default_factory=list)
    score: float | None = None
    passed: bool | None = None
    details: dict[str, Any] = Field(default_factory=dict)
    created_at: str | None = None


class RunIn(BaseModel):
    question: str = DEFAULT_QUESTION


def create_app(db_path: str | Path | None = None) -> FastAPI:
    store = TraceStore(db_path or DEFAULT_DB)
    app = FastAPI(title="AgentOps", version="0.3.0")
    app.state.store = store
    exporter = StoreExporter(store)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/")
    def dashboard() -> FileResponse:
        return FileResponse(WEB_DIR / "index.html")

    @app.post("/v1/traces")
    def ingest_trace(trace: TraceIn) -> dict[str, Any]:
        return store.put_trace(trace.model_dump())

    @app.get("/v1/traces")
    def list_traces(limit: int = 50) -> dict[str, Any]:
        return {"traces": store.list_traces(limit=limit)}

    @app.get("/v1/traces/{trace_id}")
    def get_trace(trace_id: str) -> dict[str, Any]:
        payload = store.get_trace(trace_id)
        if payload is None:
            raise HTTPException(status_code=404, detail=f"Trace {trace_id} was not found")
        payload = dict(payload)
        payload["duration_ms"] = duration_ms(payload.get("started_at"), payload.get("ended_at"))
        spans = []
        for span in payload.get("spans") or []:
            item = dict(span)
            item["duration_ms"] = duration_ms(item.get("started_at"), item.get("ended_at"))
            spans.append(item)
        payload["spans"] = spans
        payload["evaluations"] = store.list_evaluations(trace_id=trace_id)
        payload["analysis"] = store.get_analysis_for_trace(trace_id)
        return payload

    @app.post("/v1/evaluations")
    def ingest_evaluation(evaluation: EvaluationIn) -> dict[str, Any]:
        return store.put_evaluation(evaluation.model_dump())

    @app.get("/v1/evaluations")
    def list_evaluations(limit: int = 50, trace_id: str | None = None) -> dict[str, Any]:
        return {"evaluations": store.list_evaluations(limit=limit, trace_id=trace_id)}

    @app.get("/v1/evaluations/{eval_id}")
    def get_evaluation(eval_id: str) -> dict[str, Any]:
        payload = store.get_evaluation(eval_id)
        if payload is None:
            raise HTTPException(status_code=404, detail=f"Evaluation {eval_id} was not found")
        return payload

    @app.get("/v1/overview")
    def overview() -> dict[str, Any]:
        return store.overview()

    @app.post("/v1/demo")
    def run_demo(body: RunIn | None = None) -> dict[str, Any]:
        question = DEFAULT_QUESTION if body is None else body.question
        result = run_local_demo(question=question, exporter=exporter, export=True)
        store.put_evaluation(result["evaluation"])
        return result

    @app.post("/v1/stress/{scenario}")
    def run_stress_scenario(scenario: str, body: RunIn | None = None) -> dict[str, Any]:
        if scenario not in SCENARIOS:
            raise HTTPException(status_code=404, detail=f"Unknown stress scenario {scenario}")
        question = DEFAULT_QUESTION if body is None else body.question
        result = run_stress(scenario, question=question, exporter=exporter, export=True)
        store.put_evaluation(result["evaluation"])
        return result

    @app.post("/v1/traces/{trace_id}/replay")
    def replay(trace_id: str) -> dict[str, Any]:
        payload = store.get_trace(trace_id)
        if payload is None:
            raise HTTPException(status_code=404, detail=f"Trace {trace_id} was not found")
        result = replay_trace(payload, exporter=exporter, export=True)
        store.put_evaluation(result["evaluation"])
        return result

    @app.post("/v1/traces/{trace_id}/analyze")
    def analyze(trace_id: str) -> dict[str, Any]:
        payload = store.get_trace(trace_id)
        if payload is None:
            raise HTTPException(status_code=404, detail=f"Trace {trace_id} was not found")
        evaluations = store.list_evaluations(trace_id=trace_id, limit=1)
        evaluation = evaluations[0] if evaluations else None
        analysis = analyze_trace(payload, evaluation=evaluation)
        return store.put_analysis(analysis)

    @app.get("/v1/traces/{trace_id}/analysis")
    def get_analysis(trace_id: str) -> dict[str, Any]:
        payload = store.get_analysis_for_trace(trace_id)
        if payload is None:
            raise HTTPException(status_code=404, detail=f"No analysis stored for trace {trace_id}")
        return payload

    @app.post("/v1/benchmark")
    def benchmark() -> dict[str, Any]:
        return run_benchmark(store=store, exporter=exporter, export=True)

    @app.get("/v1/benchmarks")
    def list_benchmarks(limit: int = 20) -> dict[str, Any]:
        return {"benchmarks": store.list_benchmarks(limit=limit)}

    @app.get("/v1/benchmarks/{benchmark_id}")
    def get_benchmark(benchmark_id: str) -> dict[str, Any]:
        payload = store.get_benchmark(benchmark_id)
        if payload is None:
            raise HTTPException(status_code=404, detail=f"Benchmark {benchmark_id} was not found")
        return payload

    @app.post("/v1/redteam")
    def redteam() -> dict[str, Any]:
        return run_redteam(store=store, exporter=exporter, export=True)

    @app.get("/v1/redteam")
    def list_redteam(limit: int = 20) -> dict[str, Any]:
        return {"reports": store.list_redteam_reports(limit=limit)}

    @app.get("/v1/redteam/{report_id}")
    def get_redteam(report_id: str) -> dict[str, Any]:
        payload = store.get_redteam_report(report_id)
        if payload is None:
            raise HTTPException(status_code=404, detail=f"Red team report {report_id} was not found")
        return payload

    if WEB_DIR.exists():
        app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")

    return app
