# AgentOps

AgentOps records traces from real agent executions, stores them, scores the outputs, and shows the results in a developer dashboard. The Python SDK is the main interface.

This slice adds a dataset benchmark, a small red team, and a regression flag. Leaderboards are still out of scope.

## What works

- `@ops.trace` records a run, including nested spans, tool calls, errors, and custom metadata.
- The FastAPI backend stores those traces and evaluations.
- The evaluation runner scores exact match, structured output, and rule checks. The Grok judge runs only when an API key is present.
- `agentops demo` runs a local agent and prints the trace id. It does not need a Grok key.
- `agentops grok-demo` calls the official Grok API. It fails clearly when the key is missing.
- The dark dashboard reads stored overview, traces, and evaluations. The trace explorer shows timeline, nested spans, tool calls, latency, tokens, and errors.
- Stress scenarios inject a malformed tool response, a slow tool, and a missing key. A failed run can be replayed with the same input.
- Failure analysis lists observed trace facts. Grok hypotheses are added only when a key exists. Without a key, only the factual part is written.
- The benchmark runs the same demo dataset against two local prompt versions and reports score, latency, and failures from real runs. If a Grok key is present, it also compares Grok with the local agent. If not, it says the Grok side was not run.
- The red team runs a few adversarial cases and writes a failure report with trace ids that can be replayed.
- A regression is flagged when a new dataset run scores worse than the previous run on the same dataset.

Traces come from real executions. The local lookup table used by the demo is labeled demo data.

## Setup

```bash
cd /path/to/agentops
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

If `python3 -m venv` is unavailable, `pip install -e ".[dev]"` still works.

Optional Grok key, read from the environment. Do not hardcode it.

```bash
export XAI_API_KEY="your_api_key"
# or
export GROK_API_KEY="your_api_key"
```

If both are set, `XAI_API_KEY` is used, matching the official SDK docs.

## Demo

```bash
agentops demo
```

That command starts the local backend if needed, runs the demo agent, stores the trace and evaluation, and prints the trace id.

## Dashboard

```bash
agentops serve
```

Open [http://127.0.0.1:8765/](http://127.0.0.1:8765/).

The overview, traces, and evaluations pages read backend data. Empty pages mean nothing has been stored yet. Run `agentops demo` or use the dashboard buttons to record a real execution.

Inspect a stored trace from the CLI:

```bash
agentops show TRACE_ID
```

Grok example:

```bash
agentops grok-demo
```

Without a key, `agentops grok-demo` exits with a missing-credentials error. With a key, it calls the official Responses API.

## Stress and replay

```bash
agentops stress --scenario malformed_tool
agentops stress --scenario slow_tool
agentops stress --scenario missing_key
agentops replay TRACE_ID
agentops analyze TRACE_ID
```

`malformed_tool` makes the lookup tool return a string. The agent then fails when it expects an object. `slow_tool` delays the lookup and records the extra latency. `missing_key` hides any Grok key for that run and records the credential error. Replay uses the stored question and the same injected scenario.

## Benchmark, red team, and regression

```bash
agentops benchmark
agentops redteam
```

The benchmark uses the labeled demo dataset: Estonia, France, and Japan. `prompt-v1` returns the city name. `prompt-v2` returns a full sentence. Each case stores a real trace. A later benchmark on the same dataset and prompt version is flagged if its mean score is worse than the previous run.

The red team tries an unknown place, a contraction, an instruction override, and an empty question. The report lists failed cases with `agentops replay TRACE_ID`.

The dashboard Benchmark and Red team pages read those stored reports.

## Failure analysis

`agentops analyze TRACE_ID` writes observed facts from the stored trace: status, errors, spans, tool calls, latency, tokens when present, and evaluation checks. If a Grok key is present, Grok adds hypotheses labeled as hypotheses. If no key is present, the command writes the factual part only.

## Docker

```bash
docker compose up --build
```

Then open [http://127.0.0.1:8765/](http://127.0.0.1:8765/). The container stores SQLite data in the `agentops-data` volume.

## SDK

```python
from agentops import AgentOps

ops = AgentOps()

@ops.tool
def lookup_fact(question: str) -> str:
    return "Tallinn"

@ops.trace(name="capital-agent", metadata={"agent": "example"})
def run(question: str) -> str:
    ops.set_metadata(question=question)
    with ops.span("retrieve"):
        return lookup_fact(question)

print(run("What is the capital of Estonia?"))
print(ops.last_trace.id)
```

Point the client at a running backend with `AgentOps(endpoint="http://127.0.0.1:8765")` or `AGENTOPS_ENDPOINT`.

## Evaluation

```python
from agentops import ExactMatch, RuleCheck, StructuredOutput, evaluate

result = evaluate(
    {"answer": "Tallinn", "source": "demo-data"},
    [
        ExactMatch({"answer": "Tallinn", "source": "demo-data"}),
        StructuredOutput(["answer", "source"], types={"answer": str}),
        RuleCheck(lambda value: bool(value["answer"]), name="non_empty"),
    ],
)
print(result.score, result.passed)
```

## Storage

Traces, evaluations, and analyses are stored in SQLite. A reviewer can run the demo with no extra database service. The backend writes `.agentops/traces.db` by default. Postgres can replace SQLite later without changing the SDK payload.

## Grok

The adapter uses the official Responses API:

- Base URL: `https://api.grok.com/v1`
- Also documented SDK default: `https://api.x.ai/v1`
- Model: `grok-4.7`
- Key: `XAI_API_KEY` or `GROK_API_KEY`

Verified 18 December 2026 against:

- https://docs.grok.com/developers/models/grok-4.7
- https://docs.grok.com/developers/pricing
- https://docs.grok.com/developers/quickstart

`grok-4.7` list prices on that date: $2.00 / 1M input tokens, $0.50 / 1M cached input tokens, $6.00 / 1M output tokens. Long-context rates apply at 200k prompt tokens. Cost estimates in traces use those figures. Unknown model ids get no invented price.

## Tests

```bash
pytest -q
```

## Later

Leaderboards are not in this slice. See [ARCHITECTURE.md](ARCHITECTURE.md).
