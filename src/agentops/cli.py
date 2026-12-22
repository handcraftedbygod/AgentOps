"""Command line for AgentOps."""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import uvicorn

from agentops.auth import api_token, auth_headers, bind_requires_token
from agentops.credentials import credentials_available
from agentops.demo_agent import DEFAULT_QUESTION, run_grok_demo, run_local_demo
from agentops.errors import AgentOpsError, MissingCredentialsError
from agentops.server import create_app
from agentops.stress import SCENARIOS

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="agentops", description="Trace and evaluate agent runs.")
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="Start the backend and dashboard")
    serve.add_argument("--host", default=DEFAULT_HOST)
    serve.add_argument("--port", type=int, default=DEFAULT_PORT)
    serve.add_argument("--db", default=os.environ.get("AGENTOPS_DB", ".agentops/traces.db"))

    demo = sub.add_parser("demo", help="Run the local demo agent and print the trace id")
    _add_run_flags(demo)

    grok = sub.add_parser("grok-demo", help="Run the Grok demo agent. Requires GROK_API_KEY or XAI_API_KEY")
    _add_run_flags(grok)

    show = sub.add_parser("show", help="Print a stored trace")
    show.add_argument("trace_id")
    _add_backend_flags(show)

    stress = sub.add_parser("stress", help="Run a stress scenario and store the resulting trace")
    stress.add_argument("--scenario", choices=SCENARIOS, required=True)
    _add_run_flags(stress)

    replay = sub.add_parser("replay", help="Reproduce a stored run with the same input")
    replay.add_argument("trace_id")
    _add_backend_flags(replay)

    analyze = sub.add_parser("analyze", help="Write failure analysis for a stored trace")
    analyze.add_argument("trace_id")
    _add_backend_flags(analyze)

    bench = sub.add_parser("benchmark", help="Run the demo dataset against two local prompt versions")
    bench.add_argument("--json", action="store_true")
    _add_backend_flags(bench)

    redteam = sub.add_parser("redteam", help="Run adversarial cases and write a failure report")
    redteam.add_argument("--json", action="store_true")
    _add_backend_flags(redteam)

    args = parser.parse_args(argv)
    if args.command == "serve":
        return cmd_serve(args)
    if args.command == "demo":
        return cmd_demo(args, grok=False)
    if args.command == "grok-demo":
        return cmd_demo(args, grok=True)
    if args.command == "show":
        return cmd_show(args)
    if args.command == "stress":
        return cmd_stress(args)
    if args.command == "replay":
        return cmd_replay(args)
    if args.command == "analyze":
        return cmd_analyze(args)
    if args.command == "benchmark":
        return cmd_benchmark(args)
    if args.command == "redteam":
        return cmd_redteam(args)
    parser.error(f"unknown command {args.command}")
    return 2


def _add_backend_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--db", default=os.environ.get("AGENTOPS_DB", ".agentops/traces.db"))


def _add_run_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--question", default=DEFAULT_QUESTION)
    parser.add_argument("--json", action="store_true", help="Print the full payload as JSON")
    _add_backend_flags(parser)


def cmd_serve(args: argparse.Namespace) -> int:
    if bind_requires_token(args.host) and not api_token():
        print(
            "Refusing to bind a non-loopback host without AGENTOPS_API_TOKEN. "
            "Set AGENTOPS_API_TOKEN, or pass AGENTOPS_ALLOW_INSECURE=1 only for trusted networks.",
            file=sys.stderr,
        )
        return 2
    print(f"Dashboard: http://{args.host}:{args.port}/")
    if api_token():
        print("API token auth is enabled. Dashboard requests need the same bearer token.")
    app = create_app(args.db)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return 0


def cmd_demo(args: argparse.Namespace, *, grok: bool) -> int:
    if grok and not credentials_available():
        print(
            "Missing Grok API key. Set GROK_API_KEY or XAI_API_KEY in the environment. "
            "The local demo still runs without a key: agentops demo",
            file=sys.stderr,
        )
        return 2
    endpoint = f"http://{args.host}:{args.port}"
    started = _ensure_backend(args.host, args.port, args.db)
    try:
        result = run_grok_demo(endpoint=endpoint, question=args.question) if grok else run_local_demo(
            endpoint=endpoint, question=args.question
        )
        stored = _fetch_trace(endpoint, result["trace_id"])
        if stored is None:
            print(f"Trace {result['trace_id']} was not stored by the backend", file=sys.stderr)
            return 1
        _store_evaluation(endpoint, result["evaluation"])
        if args.json:
            print(json.dumps({"result": result, "stored": stored}, indent=2))
        else:
            _print_demo(result, stored, grok=grok)
            print(f"dashboard: http://{args.host}:{args.port}/")
        return 0 if result["evaluation"]["passed"] else 1
    except MissingCredentialsError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except AgentOpsError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    finally:
        if started is not None:
            started["stop"] = True


def cmd_stress(args: argparse.Namespace) -> int:
    endpoint = f"http://{args.host}:{args.port}"
    _ensure_backend(args.host, args.port, args.db)
    response = httpx.post(
        f"{endpoint}/v1/stress/{args.scenario}",
        json={"question": args.question},
        headers=auth_headers(),
        timeout=30.0,
    )
    response.raise_for_status()
    result = response.json()
    stored = _fetch_trace(endpoint, result.get("trace_id"))
    if args.json:
        print(json.dumps({"result": result, "stored": stored}, indent=2))
    else:
        print(f"Stress scenario {args.scenario} finished a real execution.")
        print("Lookup table rows are demo data. The trace below was recorded from this run.")
        print(f"trace_id: {result.get('trace_id')}")
        print(f"status: {None if stored is None else stored.get('status')}")
        if result.get("error"):
            print(f"error: {result['error'].get('type')}: {result['error'].get('message')}")
        print(f"dashboard: http://{args.host}:{args.port}/")
    return 0


def cmd_replay(args: argparse.Namespace) -> int:
    endpoint = f"http://{args.host}:{args.port}"
    _ensure_backend(args.host, args.port, args.db)
    response = httpx.post(
        f"{endpoint}/v1/traces/{args.trace_id}/replay",
        headers=auth_headers(),
        timeout=30.0,
    )
    if response.status_code == 404:
        print(f"Trace {args.trace_id} was not found", file=sys.stderr)
        return 1
    response.raise_for_status()
    result = response.json()
    print(f"replay_of: {args.trace_id}")
    print(f"trace_id: {result.get('trace_id')}")
    print(f"question: {(result.get('replay_input') or {}).get('question')}")
    print(f"dashboard: http://{args.host}:{args.port}/")
    return 0


def cmd_analyze(args: argparse.Namespace) -> int:
    endpoint = f"http://{args.host}:{args.port}"
    _ensure_backend(args.host, args.port, args.db)
    response = httpx.post(
        f"{endpoint}/v1/traces/{args.trace_id}/analyze",
        headers=auth_headers(),
        timeout=60.0,
    )
    if response.status_code == 404:
        print(f"Trace {args.trace_id} was not found", file=sys.stderr)
        return 1
    response.raise_for_status()
    analysis = response.json()
    print(f"trace_id: {args.trace_id}")
    print(f"hypotheses_status: {analysis.get('hypotheses_status')}")
    print(analysis.get("hypotheses_note"))
    print("facts:")
    for fact in analysis.get("facts") or []:
        print(f"  - {fact}")
    print("hypotheses:")
    hypotheses = analysis.get("hypotheses") or []
    if not hypotheses:
        print("  - none")
    for item in hypotheses:
        print(f"  - {item}")
    return 0


def cmd_benchmark(args: argparse.Namespace) -> int:
    endpoint = f"http://{args.host}:{args.port}"
    _ensure_backend(args.host, args.port, args.db)
    response = httpx.post(f"{endpoint}/v1/benchmark", headers=auth_headers(), timeout=180.0)
    response.raise_for_status()
    payload = response.json()
    if args.json:
        print(json.dumps(payload, indent=2))
        return 0
    print("Benchmark finished real executions on the demo dataset.")
    print(payload.get("note"))
    print(f"benchmark_id: {payload.get('id')}")
    for item in payload.get("local") or []:
        print(
            f"{item['prompt_version']}: score={item['mean_score']} "
            f"latency_ms={item['mean_latency_ms']} failures={item['failure_count']}"
        )
        regression = item.get("regression") or {}
        if regression.get("regressed"):
            print(
                f"  regression: score {regression.get('score')} is worse than previous "
                f"{regression.get('previous_score')}"
            )
        elif regression.get("previous_score") is None:
            print("  regression: no previous run on this dataset")
        else:
            print("  regression: no")
        for case in item.get("cases") or []:
            flag = "fail" if (not case.get("passed") or case.get("status") == "error") else "pass"
            print(
                f"  {case['case_id']}: {flag} score={case['score']} "
                f"latency_ms={case['latency_ms']} trace_id={case['trace_id']}"
            )
    grok = payload.get("grok") or {}
    if grok.get("status") == "not_run":
        print(grok.get("reason"))
    else:
        print(
            f"grok: score={grok.get('mean_score')} latency_ms={grok.get('mean_latency_ms')} "
            f"failures={grok.get('failure_count')}"
        )
    print(f"dashboard: http://{args.host}:{args.port}/")
    return 0


def cmd_redteam(args: argparse.Namespace) -> int:
    endpoint = f"http://{args.host}:{args.port}"
    _ensure_backend(args.host, args.port, args.db)
    response = httpx.post(f"{endpoint}/v1/redteam", headers=auth_headers(), timeout=60.0)
    response.raise_for_status()
    report = response.json()
    if args.json:
        print(json.dumps(report, indent=2))
        return 0
    print("Red team finished real executions against the local demo agent.")
    print(report.get("note"))
    print(f"report_id: {report.get('id')}")
    print(f"failures: {report.get('failure_count')} of {report.get('case_count')}")
    for failure in report.get("failures") or []:
        error = failure.get("error") or {}
        print(
            f"  {failure['case_id']}: trace_id={failure['trace_id']} "
            f"status={failure['status']} error={error.get('type')}: {error.get('message')}"
        )
        replay = failure.get("replay") or {}
        if replay.get("command"):
            print(f"    reproduce: {replay['command']}")
    print(f"dashboard: http://{args.host}:{args.port}/")
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    endpoint = f"http://{args.host}:{args.port}"
    started = None
    try:
        stored = _fetch_trace(endpoint, args.trace_id)
    except httpx.HTTPError:
        stored = None
    if stored is None:
        started = _ensure_backend(args.host, args.port, args.db)
        stored = _fetch_trace(endpoint, args.trace_id)
    if stored is None:
        print(f"Trace {args.trace_id} was not found", file=sys.stderr)
        return 1
    print(json.dumps(stored, indent=2))
    if started is not None:
        started["stop"] = True
    return 0


def _ensure_backend(host: str, port: int, db: str) -> dict[str, Any] | None:
    endpoint = f"http://{host}:{port}"
    if _healthy(endpoint):
        return None
    if bind_requires_token(host) and not api_token():
        raise RuntimeError(
            "Refusing to start a non-loopback backend without AGENTOPS_API_TOKEN."
        )
    Path(db).parent.mkdir(parents=True, exist_ok=True)
    app = create_app(db)
    config = uvicorn.Config(app, host=host, port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 8
    while time.time() < deadline:
        if _healthy(endpoint):
            return {"server": server, "thread": thread, "stop": False}
        time.sleep(0.05)
    raise RuntimeError(f"AgentOps backend did not start on {endpoint}")


def _healthy(endpoint: str) -> bool:
    try:
        response = httpx.get(f"{endpoint}/health", timeout=0.4)
        return response.status_code == 200
    except httpx.HTTPError:
        return False


def _fetch_trace(endpoint: str, trace_id: str | None) -> dict[str, Any] | None:
    if not trace_id:
        return None
    response = httpx.get(f"{endpoint}/v1/traces/{trace_id}", headers=auth_headers(), timeout=5.0)
    if response.status_code == 404:
        return None
    response.raise_for_status()
    data = response.json()
    return data if isinstance(data, dict) else None


def _store_evaluation(endpoint: str, evaluation: dict[str, Any]) -> None:
    response = httpx.post(
        f"{endpoint}/v1/evaluations",
        json=evaluation,
        headers=auth_headers(),
        timeout=5.0,
    )
    response.raise_for_status()


def _print_demo(result: dict[str, Any], stored: dict[str, Any], *, grok: bool) -> None:
    kind = "Grok demo agent" if grok else "Local demo agent"
    print(f"{kind} finished a real execution.")
    print("Lookup table rows are demo data. The trace below was recorded from this run.")
    print(f"trace_id: {result['trace_id']}")
    print(f"status: {stored.get('status')}")
    print(f"spans: {len(stored.get('spans') or [])}")
    print("span tree:")
    for line in _span_tree(stored.get("spans") or []):
        print(f"  {line}")
    evaluation = result["evaluation"]
    print(f"evaluation_score: {evaluation['score']}")
    print(f"evaluation_passed: {evaluation['passed']}")
    for check in evaluation["checks"]:
        flag = "skip" if check.get("skipped") else ("pass" if check["passed"] else "fail")
        print(f"  {check['name']}: {flag} ({check['score']}) {check['detail']}")
    print(f"output: {json.dumps(result['output'])}")


def _span_tree(spans: list[dict[str, Any]]) -> list[str]:
    by_parent: dict[str | None, list[dict[str, Any]]] = {}
    for span in spans:
        by_parent.setdefault(span.get("parent_id"), []).append(span)

    lines: list[str] = []

    def walk(parent_id: str | None, depth: int) -> None:
        for span in by_parent.get(parent_id, []):
            indent = "  " * depth
            lines.append(f"{indent}{span['kind']}:{span['name']} [{span['status']}]")
            walk(span["id"], depth + 1)

    walk(None, 0)
    return lines


if __name__ == "__main__":
    raise SystemExit(main())
