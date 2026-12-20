"""SQLite store for traces and evaluation runs.

SQLite is the first-slice store so a reviewer can run the demo with no extra
services. Postgres can replace this later without changing the SDK payload.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

from agentops.records import Trace, new_id, utc_now


class TraceStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init()

    def _init(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS traces (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    status TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    ended_at TEXT,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS evaluations (
                    id TEXT PRIMARY KEY,
                    trace_id TEXT,
                    created_at TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS analyses (
                    id TEXT PRIMARY KEY,
                    trace_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS benchmarks (
                    id TEXT PRIMARY KEY,
                    dataset_id TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS redteam_reports (
                    id TEXT PRIMARY KEY,
                    created_at TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS dataset_runs (
                    id TEXT PRIMARY KEY,
                    dataset_id TEXT NOT NULL,
                    agent TEXT NOT NULL,
                    prompt_version TEXT NOT NULL,
                    score REAL NOT NULL,
                    created_at TEXT NOT NULL,
                    payload TEXT NOT NULL
                );
                """
            )
            self._conn.commit()

    def put_trace(self, payload: dict[str, Any]) -> dict[str, Any]:
        trace = Trace.from_dict(payload)
        blob = json.dumps(trace.to_dict())
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO traces (id, name, status, started_at, ended_at, payload)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name,
                    status=excluded.status,
                    started_at=excluded.started_at,
                    ended_at=excluded.ended_at,
                    payload=excluded.payload
                """,
                (trace.id, trace.name, trace.status, trace.started_at, trace.ended_at, blob),
            )
            self._conn.commit()
        return trace.to_dict()

    def get_trace(self, trace_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT payload FROM traces WHERE id = ?", (trace_id,)).fetchone()
        if row is None:
            return None
        return json.loads(row["payload"])

    def list_traces(self, *, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT payload FROM traces ORDER BY started_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        traces = []
        for row in rows:
            payload = json.loads(row["payload"])
            traces.append(
                {
                    "id": payload["id"],
                    "name": payload["name"],
                    "status": payload["status"],
                    "started_at": payload["started_at"],
                    "ended_at": payload.get("ended_at"),
                    "metadata": payload.get("metadata") or {},
                    "span_count": len(payload.get("spans") or []),
                    "duration_ms": duration_ms(payload.get("started_at"), payload.get("ended_at")),
                    "error_type": (payload.get("error") or {}).get("type"),
                }
            )
        return traces

    def put_evaluation(self, payload: dict[str, Any]) -> dict[str, Any]:
        eval_id = payload.get("id") or new_id()
        record = dict(payload)
        record["id"] = eval_id
        record.setdefault("created_at", utc_now())
        blob = json.dumps(record)
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO evaluations (id, trace_id, created_at, payload)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    trace_id=excluded.trace_id,
                    created_at=excluded.created_at,
                    payload=excluded.payload
                """,
                (eval_id, record.get("trace_id"), record["created_at"], blob),
            )
            self._conn.commit()
        return record

    def get_evaluation(self, eval_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT payload FROM evaluations WHERE id = ?",
                (eval_id,),
            ).fetchone()
        if row is None:
            return None
        return json.loads(row["payload"])

    def list_evaluations(self, *, limit: int = 50, trace_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            if trace_id:
                rows = self._conn.execute(
                    "SELECT payload FROM evaluations WHERE trace_id = ? ORDER BY created_at DESC LIMIT ?",
                    (trace_id, limit),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT payload FROM evaluations ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [json.loads(row["payload"]) for row in rows]

    def put_analysis(self, payload: dict[str, Any]) -> dict[str, Any]:
        analysis_id = payload.get("id") or new_id()
        record = dict(payload)
        record["id"] = analysis_id
        record.setdefault("created_at", utc_now())
        blob = json.dumps(record)
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO analyses (id, trace_id, created_at, payload)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    trace_id=excluded.trace_id,
                    created_at=excluded.created_at,
                    payload=excluded.payload
                """,
                (analysis_id, record["trace_id"], record["created_at"], blob),
            )
            self._conn.commit()
        return record

    def get_analysis_for_trace(self, trace_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT payload FROM analyses WHERE trace_id = ? ORDER BY created_at DESC LIMIT 1",
                (trace_id,),
            ).fetchone()
        if row is None:
            return None
        return json.loads(row["payload"])

    def put_benchmark(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._put_json("benchmarks", payload, extra=("dataset_id", payload.get("dataset_id") or "demo-data"))

    def get_benchmark(self, benchmark_id: str) -> dict[str, Any] | None:
        return self._get_json("benchmarks", benchmark_id)

    def list_benchmarks(self, *, limit: int = 20) -> list[dict[str, Any]]:
        return self._list_json("benchmarks", limit=limit)

    def put_redteam_report(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._put_json("redteam_reports", payload)

    def get_redteam_report(self, report_id: str) -> dict[str, Any] | None:
        return self._get_json("redteam_reports", report_id)

    def list_redteam_reports(self, *, limit: int = 20) -> list[dict[str, Any]]:
        return self._list_json("redteam_reports", limit=limit)

    def put_dataset_run(self, payload: dict[str, Any]) -> dict[str, Any]:
        run_id = payload.get("id") or new_id()
        record = dict(payload)
        record["id"] = run_id
        record.setdefault("created_at", utc_now())
        blob = json.dumps(record)
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO dataset_runs (id, dataset_id, agent, prompt_version, score, created_at, payload)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    record["dataset_id"],
                    record["agent"],
                    record["prompt_version"],
                    float(record["score"]),
                    record["created_at"],
                    blob,
                ),
            )
            self._conn.commit()
        return record

    def previous_dataset_run(
        self,
        *,
        dataset_id: str,
        agent: str,
        prompt_version: str,
    ) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT payload FROM dataset_runs
                WHERE dataset_id = ? AND agent = ? AND prompt_version = ?
                ORDER BY created_at DESC LIMIT 1
                """,
                (dataset_id, agent, prompt_version),
            ).fetchone()
        if row is None:
            return None
        return json.loads(row["payload"])

    def _put_json(
        self,
        table: str,
        payload: dict[str, Any],
        extra: tuple[str, Any] | None = None,
    ) -> dict[str, Any]:
        record_id = payload.get("id") or new_id()
        record = dict(payload)
        record["id"] = record_id
        record.setdefault("created_at", utc_now())
        blob = json.dumps(record)
        with self._lock:
            if extra is None:
                self._conn.execute(
                    f"INSERT INTO {table} (id, created_at, payload) VALUES (?, ?, ?) "
                    "ON CONFLICT(id) DO UPDATE SET created_at=excluded.created_at, payload=excluded.payload",
                    (record_id, record["created_at"], blob),
                )
            else:
                column, value = extra
                self._conn.execute(
                    f"INSERT INTO {table} (id, {column}, created_at, payload) VALUES (?, ?, ?, ?) "
                    f"ON CONFLICT(id) DO UPDATE SET {column}=excluded.{column}, created_at=excluded.created_at, payload=excluded.payload",
                    (record_id, value, record["created_at"], blob),
                )
            self._conn.commit()
        return record

    def _get_json(self, table: str, record_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(f"SELECT payload FROM {table} WHERE id = ?", (record_id,)).fetchone()
        if row is None:
            return None
        return json.loads(row["payload"])

    def _list_json(self, table: str, *, limit: int) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                f"SELECT payload FROM {table} ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [json.loads(row["payload"]) for row in rows]

    def overview(self) -> dict[str, Any]:
        traces = self.list_traces(limit=500)
        evaluations = self.list_evaluations(limit=500)
        error_count = sum(1 for item in traces if item.get("status") == "error")
        ok_count = sum(1 for item in traces if item.get("status") == "ok")
        pass_count = sum(1 for item in evaluations if item.get("passed") is True)
        fail_count = sum(1 for item in evaluations if item.get("passed") is False)
        return {
            "trace_count": len(traces),
            "ok_count": ok_count,
            "error_count": error_count,
            "evaluation_count": len(evaluations),
            "evaluation_pass_count": pass_count,
            "evaluation_fail_count": fail_count,
            "recent_traces": traces[:8],
            "recent_evaluations": evaluations[:8],
            "latest_benchmark": (self.list_benchmarks(limit=1) or [None])[0],
            "latest_redteam": (self.list_redteam_reports(limit=1) or [None])[0],
        }

    def close(self) -> None:
        with self._lock:
            self._conn.close()


def duration_ms(started_at: str | None, ended_at: str | None) -> float | None:
    if not started_at or not ended_at:
        return None
    from datetime import datetime

    try:
        start = datetime.fromisoformat(started_at)
        end = datetime.fromisoformat(ended_at)
    except ValueError:
        return None
    return round((end - start).total_seconds() * 1000, 3)
