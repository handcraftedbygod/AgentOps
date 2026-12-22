"""FastAPI backend that stores traces from real executions and serves the dashboard."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from agentops.analysis import analyze_trace
from agentops.auth import api_token, extract_bearer, token_matches
from agentops.benchmark import run_benchmark
from agentops.datasets import get_dataset, list_datasets, validate_dataset
from agentops.demo_agent import DEFAULT_QUESTION, run_local_demo
from agentops.export import StoreExporter
from agentops.insights import failure_patterns, recommendations
from agentops.redteam import run_redteam
from agentops.store import TraceStore, duration_ms
from agentops.stress import SCENARIOS, replay_trace, run_stress

DEFAULT_DB = Path(os.environ.get("AGENTOPS_DB", ".agentops/traces.db"))
WEB_DIR = Path(__file__).resolve().parent / "web"
MAX_BODY_BYTES = 2_000_000
MAX_SPANS = 500
ID_RE = re.compile(r"^[A-Za-z0-9._:-]{8,128}$")


class TraceIn(BaseModel):
    id: str = Field(min_length=8, max_length=128)
    name: str = Field(min_length=1, max_length=200)
    started_at: str = Field(min_length=1, max_length=64)
    ended_at: str | None = Field(default=None, max_length=64)
    status: str = Field(min_length=1, max_length=32)
    input: Any = None
    output: Any = None
    error: dict[str, Any] | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    spans: list[dict[str, Any]] = Field(default_factory=list, max_length=MAX_SPANS)

    @field_validator("id")
    @classmethod
    def validate_id(cls, value: str) -> str:
        if not ID_RE.match(value):
            raise ValueError("id must be 8-128 characters of letters, digits, '.', '_', ':', or '-'")
        return value


class EvaluationIn(BaseModel):
    id: str | None = Field(default=None, max_length=128)
    trace_id: str | None = Field(default=None, max_length=128)
    output: Any = None
    expected: Any = None
    checks: list[dict[str, Any]] = Field(default_factory=list, max_length=100)
    score: float | None = None
    passed: bool | None = None
    details: dict[str, Any] = Field(default_factory=dict)
    created_at: str | None = None

    @field_validator("id", "trace_id")
    @classmethod
    def validate_optional_id(cls, value: str | None) -> str | None:
        if value is None:
            return value
        if not ID_RE.match(value):
            raise ValueError("id must be 8-128 characters of letters, digits, '.', '_', ':', or '-'")
        return value


class RunIn(BaseModel):
    question: str = Field(default=DEFAULT_QUESTION, max_length=4_000)


class DatasetIn(BaseModel):
    id: str | None = Field(default=None, max_length=128)
    name: str = Field(min_length=1, max_length=200)
    label: str = Field(default="user", max_length=64)
    cases: list[dict[str, Any]] = Field(min_length=1, max_length=200)


class BenchmarkIn(BaseModel):
    dataset_id: str | None = Field(default=None, max_length=128)


def create_app(db_path: str | Path | None = None) -> FastAPI:
    store = TraceStore(db_path or DEFAULT_DB)
    app = FastAPI(title="AgentOps", version="0.4.0")
    app.state.store = store
    exporter = StoreExporter(store)

    @app.middleware("http")
    async def limit_and_auth(request: Request, call_next):  # type: ignore[no-untyped-def]
        length = request.headers.get("content-length")
        if length:
            try:
                if int(length) > MAX_BODY_BYTES:
                    return JSONResponse({"detail": "Payload too large"}, status_code=413)
            except ValueError:
                return JSONResponse({"detail": "Invalid Content-Length"}, status_code=400)
        token = api_token()
        if token and request.url.path.startswith("/v1/"):
            provided = extract_bearer(request.headers.get("authorization"))
            if not token_matches(provided, token):
                return JSONResponse({"detail": "Unauthorized"}, status_code=401)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        if request.url.path == "/" or request.url.path.startswith("/static/"):
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'"
            )
        return response

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/")
    def dashboard() -> FileResponse:
        return FileResponse(WEB_DIR / "index.html")

    @app.post("/v1/traces")
    def ingest_trace(trace: TraceIn) -> dict[str, Any]:
        try:
            return store.put_trace(trace.model_dump())
        except (KeyError, TypeError, ValueError) as exc:
            raise HTTPException(status_code=422, detail=f"Trace payload is invalid: {exc}") from exc

    @app.get("/v1/traces")
    def list_traces(limit: int = Query(50, ge=1, le=500)) -> dict[str, Any]:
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
        payload["cost"] = _trace_cost(payload)
        return payload

    @app.post("/v1/evaluations")
    def ingest_evaluation(evaluation: EvaluationIn) -> dict[str, Any]:
        return store.put_evaluation(evaluation.model_dump())

    @app.get("/v1/evaluations")
    def list_evaluations(
        limit: int = Query(50, ge=1, le=500),
        trace_id: str | None = None,
    ) -> dict[str, Any]:
        return {"evaluations": store.list_evaluations(limit=limit, trace_id=trace_id)}

    @app.get("/v1/evaluations/{eval_id}")
    def get_evaluation(eval_id: str) -> dict[str, Any]:
        payload = store.get_evaluation(eval_id)
        if payload is None:
            raise HTTPException(status_code=404, detail=f"Evaluation {eval_id} was not found")
        return payload

    @app.get("/v1/overview")
    def overview() -> dict[str, Any]:
        payload = store.overview()
        payload["patterns"] = failure_patterns(store)
        payload["recommendations"] = recommendations(store)
        return payload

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
    def benchmark(body: BenchmarkIn | None = None) -> dict[str, Any]:
        dataset = None
        if body is not None and body.dataset_id:
            dataset = get_dataset(store, body.dataset_id)
            if dataset is None:
                raise HTTPException(status_code=404, detail=f"Dataset {body.dataset_id} was not found")
        return run_benchmark(store=store, exporter=exporter, export=True, dataset=dataset)

    @app.get("/v1/benchmarks")
    def list_benchmarks(limit: int = Query(20, ge=1, le=100)) -> dict[str, Any]:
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
    def list_redteam(limit: int = Query(20, ge=1, le=100)) -> dict[str, Any]:
        return {"reports": store.list_redteam_reports(limit=limit)}

    @app.get("/v1/redteam/{report_id}")
    def get_redteam(report_id: str) -> dict[str, Any]:
        payload = store.get_redteam_report(report_id)
        if payload is None:
            raise HTTPException(status_code=404, detail=f"Red team report {report_id} was not found")
        return payload

    @app.get("/v1/datasets")
    def datasets(limit: int = Query(50, ge=1, le=100)) -> dict[str, Any]:
        items = list_datasets(store)
        return {"datasets": items[:limit]}

    @app.post("/v1/datasets")
    def create_dataset(body: DatasetIn) -> dict[str, Any]:
        try:
            record = validate_dataset(body.model_dump())
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return store.put_dataset(record)

    @app.get("/v1/datasets/{dataset_id}")
    def read_dataset(dataset_id: str) -> dict[str, Any]:
        payload = get_dataset(store, dataset_id)
        if payload is None:
            raise HTTPException(status_code=404, detail=f"Dataset {dataset_id} was not found")
        return payload

    @app.get("/v1/insights")
    def insights() -> dict[str, Any]:
        return {
            "patterns": failure_patterns(store),
            "recommendations": recommendations(store),
        }

    if WEB_DIR.exists():
        app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")

    return app


def _trace_cost(payload: dict[str, Any]) -> dict[str, Any]:
    estimated = 0.0
    provider = 0.0
    saw_estimated = False
    saw_provider = False
    for span in payload.get("spans") or []:
        metadata = span.get("metadata") or {}
        if metadata.get("estimated_cost_usd") is not None:
            saw_estimated = True
            estimated += float(metadata["estimated_cost_usd"])
        if metadata.get("provider_cost_usd") is not None:
            saw_provider = True
            provider += float(metadata["provider_cost_usd"])
    source = "provider" if saw_provider else ("estimate" if saw_estimated else None)
    total = provider if saw_provider else (estimated if saw_estimated else None)
    return {
        "estimated_cost_usd": round(estimated, 10) if saw_estimated else None,
        "provider_cost_usd": round(provider, 10) if saw_provider else None,
        "cost_usd": None if total is None else round(total, 10),
        "cost_source": source,
    }
