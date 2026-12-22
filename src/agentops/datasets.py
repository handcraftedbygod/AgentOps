"""User-defined evaluation datasets stored beside traces."""

from __future__ import annotations

from typing import Any

from agentops.demo_agent import DEMO_DATASET, DEMO_DATASET_ID
from agentops.records import new_id, utc_now
from agentops.store import TraceStore

MAX_CASES = 200
MAX_QUESTION = 4_000


def builtin_demo_dataset() -> dict[str, Any]:
    return {
        "id": DEMO_DATASET_ID,
        "name": "Demo capitals",
        "label": "demo-data",
        "builtin": True,
        "created_at": None,
        "cases": [
            {
                "id": item["id"],
                "question": item["question"],
                "expected_answer": item["expected_answer"],
                "source": item.get("source") or "demo-data",
            }
            for item in DEMO_DATASET
        ],
        "note": "Built-in demo dataset. Rows are demo data. Scores come from real executions.",
    }


def validate_dataset(payload: dict[str, Any]) -> dict[str, Any]:
    name = str(payload.get("name") or "").strip()
    if not name:
        raise ValueError("Dataset name is required")
    if len(name) > 200:
        raise ValueError("Dataset name is too long")
    cases_in = payload.get("cases")
    if not isinstance(cases_in, list) or not cases_in:
        raise ValueError("Dataset must include at least one case")
    if len(cases_in) > MAX_CASES:
        raise ValueError(f"Dataset cannot contain more than {MAX_CASES} cases")
    cases = []
    seen: set[str] = set()
    for index, item in enumerate(cases_in):
        if not isinstance(item, dict):
            raise ValueError(f"Case {index} must be an object")
        case_id = str(item.get("id") or f"case-{index + 1}").strip()
        question = item.get("question")
        if not isinstance(question, str):
            raise ValueError(f"Case {case_id} needs a string question")
        if len(question) > MAX_QUESTION:
            raise ValueError(f"Case {case_id} question is too long")
        if case_id in seen:
            raise ValueError(f"Duplicate case id {case_id}")
        seen.add(case_id)
        expected = item.get("expected_answer")
        if expected is not None and not isinstance(expected, (str, int, float, bool)):
            raise ValueError(f"Case {case_id} expected_answer must be a scalar or null")
        cases.append(
            {
                "id": case_id,
                "question": question,
                "expected_answer": None if expected is None else str(expected),
                "source": str(item.get("source") or "user"),
            }
        )
    dataset_id = str(payload.get("id") or new_id())
    if dataset_id == DEMO_DATASET_ID:
        raise ValueError("demo-data is reserved for the built-in dataset")
    return {
        "id": dataset_id,
        "name": name,
        "label": str(payload.get("label") or "user"),
        "builtin": False,
        "created_at": payload.get("created_at") or utc_now(),
        "cases": cases,
        "note": "User-defined dataset. Scores, latency, and failures come from real executions.",
    }


def list_datasets(store: TraceStore) -> list[dict[str, Any]]:
    return [builtin_demo_dataset(), *store.list_datasets()]


def get_dataset(store: TraceStore, dataset_id: str) -> dict[str, Any] | None:
    if dataset_id == DEMO_DATASET_ID:
        return builtin_demo_dataset()
    return store.get_dataset(dataset_id)
