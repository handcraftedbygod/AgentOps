from agentops.eval import ExactMatch, LLMJudge, RuleCheck, StructuredOutput, evaluate


def test_exact_match_structured_output_and_rules() -> None:
    output = {"answer": "Tallinn", "source": "demo-data", "question": "What is the capital of Estonia?"}
    result = evaluate(
        output,
        [
            ExactMatch(output),
            StructuredOutput(["answer", "source"], types={"answer": str}),
            RuleCheck(lambda value: value["answer"] == "Tallinn", name="capital"),
            RuleCheck(lambda value: value["source"] == "demo-data", name="demo_label"),
        ],
        expected=output,
    )
    assert result.passed is True
    assert result.score == 1.0
    assert all(check.passed for check in result.checks)


def test_evaluation_scores_failures() -> None:
    result = evaluate(
        {"answer": "Paris", "source": "demo-data"},
        [
            ExactMatch({"answer": "Tallinn", "source": "demo-data"}),
            StructuredOutput(["answer", "missing_key"]),
            RuleCheck(lambda value: value["answer"] == "Tallinn", name="capital"),
        ],
    )
    assert result.passed is False
    assert result.score == 0.0
    kinds = {check.kind: check.passed for check in result.checks}
    assert kinds["exact_match"] is False
    assert kinds["structured_output"] is False
    assert kinds["rule"] is False


def test_llm_judge_skipped_without_key() -> None:
    result = evaluate(
        {"answer": "Tallinn"},
        [
            ExactMatch({"answer": "Tallinn"}),
            LLMJudge(criterion="Mentions Tallinn"),
        ],
    )
    judge = [check for check in result.checks if check.kind == "llm_judge"][0]
    assert judge.skipped is True
    assert "GROK_API_KEY" in judge.detail
    assert result.passed is True
    assert result.score == 1.0
