"""Evaluation runner: exact match, structured output, rules, and an optional Grok judge."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Callable

from agentops.credentials import credentials_available
from agentops.errors import GrokAPIError, MissingCredentialsError
from agentops.grok import GrokClient, extract_output_text
from agentops.records import new_id, utc_now


@dataclass
class CheckResult:
    name: str
    kind: str
    passed: bool
    score: float
    detail: str
    skipped: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "kind": self.kind,
            "passed": self.passed,
            "score": self.score,
            "detail": self.detail,
            "skipped": self.skipped,
        }


@dataclass
class EvaluationResult:
    id: str
    created_at: str
    score: float
    passed: bool
    checks: list[CheckResult] = field(default_factory=list)
    trace_id: str | None = None
    output: Any = None
    expected: Any = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "created_at": self.created_at,
            "trace_id": self.trace_id,
            "score": self.score,
            "passed": self.passed,
            "output": self.output,
            "expected": self.expected,
            "checks": [check.to_dict() for check in self.checks],
        }


class ExactMatch:
    kind = "exact_match"

    def __init__(self, expected: Any, *, name: str = "exact_match") -> None:
        self.expected = expected
        self.name = name

    def run(self, output: Any, expected: Any = None) -> CheckResult:
        target = self.expected
        actual = _normalize(output)
        wanted = _normalize(target)
        passed = actual == wanted
        return CheckResult(
            name=self.name,
            kind=self.kind,
            passed=passed,
            score=1.0 if passed else 0.0,
            detail="output matched expected value" if passed else f"expected {wanted!r}, got {actual!r}",
        )


class StructuredOutput:
    kind = "structured_output"

    def __init__(
        self,
        required_keys: list[str] | None = None,
        *,
        types: dict[str, type] | None = None,
        name: str = "structured_output",
    ) -> None:
        self.required_keys = list(required_keys or [])
        self.types = dict(types or {})
        self.name = name

    def run(self, output: Any, expected: Any = None) -> CheckResult:
        data = output
        if isinstance(output, str):
            try:
                data = json.loads(output)
            except json.JSONDecodeError:
                return CheckResult(self.name, self.kind, False, 0.0, "output is not valid JSON")
        if not isinstance(data, dict):
            return CheckResult(self.name, self.kind, False, 0.0, "output is not an object")
        missing = [key for key in self.required_keys if key not in data]
        if missing:
            return CheckResult(self.name, self.kind, False, 0.0, f"missing keys: {', '.join(missing)}")
        for key, expected_type in self.types.items():
            if key in data and not isinstance(data[key], expected_type):
                return CheckResult(
                    self.name,
                    self.kind,
                    False,
                    0.0,
                    f"key {key} has type {type(data[key]).__name__}, expected {expected_type.__name__}",
                )
        if isinstance(expected, dict):
            for key, value in expected.items():
                if key in data and data[key] != value:
                    return CheckResult(
                        self.name,
                        self.kind,
                        False,
                        0.0,
                        f"key {key} expected {value!r}, got {data[key]!r}",
                    )
        return CheckResult(self.name, self.kind, True, 1.0, "structured output matched")


class RuleCheck:
    kind = "rule"

    def __init__(self, rule: Callable[[Any], bool], *, name: str, detail: str = "") -> None:
        self.rule = rule
        self.name = name
        self.detail = detail

    def run(self, output: Any, expected: Any = None) -> CheckResult:
        try:
            passed = bool(self.rule(output))
        except Exception as exc:
            return CheckResult(self.name, self.kind, False, 0.0, f"rule raised {type(exc).__name__}: {exc}")
        return CheckResult(
            name=self.name,
            kind=self.kind,
            passed=passed,
            score=1.0 if passed else 0.0,
            detail=self.detail or ("rule passed" if passed else "rule failed"),
        )


class LLMJudge:
    kind = "llm_judge"

    def __init__(
        self,
        *,
        criterion: str,
        name: str = "llm_judge",
        client: GrokClient | None = None,
        min_score: float = 0.5,
    ) -> None:
        self.criterion = criterion
        self.name = name
        self.client = client or GrokClient()
        self.min_score = min_score

    def run(self, output: Any, expected: Any = None) -> CheckResult:
        if not credentials_available():
            return CheckResult(
                name=self.name,
                kind=self.kind,
                passed=False,
                score=0.0,
                detail="LLM judge skipped because GROK_API_KEY and XAI_API_KEY are unset",
                skipped=True,
            )
        prompt = (
            "Score the candidate output against the criterion. "
            "Reply with JSON only: {\"score\": <0 to 1>, \"reason\": <string>}.\n"
            f"Criterion: {self.criterion}\n"
            f"Expected: {json.dumps(expected, default=str)}\n"
            f"Output: {json.dumps(output, default=str)}"
        )
        try:
            response = self.client.complete(prompt)
        except (GrokAPIError, MissingCredentialsError) as exc:
            return CheckResult(
                name=self.name,
                kind=self.kind,
                passed=False,
                score=0.0,
                detail=f"LLM judge skipped because the Grok call failed: {exc}",
                skipped=True,
            )
        text = extract_output_text(response)
        parsed = _parse_judge(text)
        score = parsed["score"]
        passed = score >= self.min_score
        return CheckResult(self.name, self.kind, passed, score, parsed["reason"])


def evaluate(
    output: Any,
    checks: list[Any],
    *,
    expected: Any = None,
    trace_id: str | None = None,
) -> EvaluationResult:
    results = [check.run(output, expected) for check in checks]
    scored = [item for item in results if not item.skipped]
    if scored:
        score = sum(item.score for item in scored) / len(scored)
        passed = all(item.passed for item in scored)
    else:
        score = 0.0
        passed = False
    return EvaluationResult(
        id=new_id(),
        created_at=utc_now(),
        score=round(score, 4),
        passed=passed,
        checks=results,
        trace_id=trace_id,
        output=output,
        expected=expected,
    )


def _normalize(value: Any) -> Any:
    if isinstance(value, str):
        return value.strip()
    return value


def _parse_judge(text: str) -> dict[str, Any]:
    candidate = text.strip()
    try:
        data = json.loads(candidate)
    except json.JSONDecodeError:
        start = candidate.find("{")
        end = candidate.rfind("}")
        if start == -1 or end == -1:
            return {"score": 0.0, "reason": f"judge returned non-JSON: {text}"}
        try:
            data = json.loads(candidate[start : end + 1])
        except json.JSONDecodeError:
            return {"score": 0.0, "reason": f"judge returned non-JSON: {text}"}
    try:
        score = float(data.get("score"))
    except (TypeError, ValueError):
        score = 0.0
    score = min(max(score, 0.0), 1.0)
    reason = str(data.get("reason") or "no reason given")
    return {"score": score, "reason": reason}
