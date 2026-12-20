"""Flag a regression when a new dataset run scores worse than the previous run."""

from __future__ import annotations

from typing import Any

from agentops.records import new_id, utc_now
from agentops.store import TraceStore


def record_dataset_run(
    store: TraceStore,
    *,
    dataset_id: str,
    agent: str,
    prompt_version: str,
    score: float,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    previous = store.previous_dataset_run(
        dataset_id=dataset_id,
        agent=agent,
        prompt_version=prompt_version,
    )
    current = round(float(score), 4)
    previous_score = None if previous is None else float(previous["score"])
    regressed = previous_score is not None and current < previous_score
    record = {
        "id": new_id(),
        "created_at": utc_now(),
        "dataset_id": dataset_id,
        "agent": agent,
        "prompt_version": prompt_version,
        "score": current,
        "previous_score": previous_score,
        "previous_run_id": None if previous is None else previous.get("id"),
        "regressed": regressed,
        "details": details or {},
    }
    return store.put_dataset_run(record)
