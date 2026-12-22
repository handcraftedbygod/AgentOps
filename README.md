# AgentOps

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
![Stack: FastAPI · SQLite](https://img.shields.io/badge/stack-FastAPI%20%C2%B7%20SQLite-informational)

**Trace real agent executions, store spans and tool calls in SQLite, score outputs with deterministic and LLM checks, and inspect everything in a local dark-mode dashboard.**

![Animated demo of agentops running a traced local execution with nested spans and evaluation checks, followed by a malformed tool stress scenario](docs/assets/demo.gif)

AgentOps records traces from real agent executions, stores them, scores the outputs, and shows the results in a developer dashboard. The Python SDK is the main interface. You can instrument your own agents or run the built-in demo.

## What works

- `@ops.trace` and `@ops.tool` record sync and async runs, including nested spans, tool calls, errors, and custom metadata.
- The FastAPI backend stores those traces and evaluations in SQLite.
- Optional API token auth protects `/v1` routes when `AGENTOPS_API_TOKEN` is set. Loopback serving stays open for local demos.
- The evaluation runner scores exact match, structured output, and rule checks. The Grok judge runs only when an API key is present. A failed Grok judge call is skipped instead of aborting the run.
- `agentops demo` runs a local agent and prints the trace id. It does not need a Grok key.
- `agentops grok-demo` calls the official Grok API. It fails clearly when the key is missing.
- The dashboard reads stored overview, traces, evaluations, datasets, benchmarks, red team reports, and insights. The trace explorer shows a time-aligned waterfall, span inspector, tool calls, latency, tokens, cost, and errors.
- Stress scenarios inject a malformed tool response, a slow tool, and a missing key. Replay uses the stored question and the original agent when possible.
- Failure analysis lists observed trace facts. Grok hypotheses are added only when a key exists. Without a key, only the factual part is written.
- Benchmarks run a dataset against two local prompt versions and report score, latency percentiles, and failures from real runs. If a Grok key is present, the same dataset is also run with Grok.
- User-defined datasets can be stored and benchmarked. The built-in capitals set is labeled demo data.
- The red team runs adversarial cases and writes a failure report with trace ids that can be replayed.
- Insights count failure patterns and write cost or latency recommendations from stored traces.
- A regression is flagged when a new dataset run scores worse than the previous run on the same dataset.

Traces come from real executions. Demo lookup rows are labeled demo data. Cost figures are either provider-reported (`usage.cost_in_usd_ticks`) or estimated from the verified catalog. The dashboard labels which source was used.

## Quickstart

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

# 1. Run a real traced execution + evaluation (no API key required)
agentops demo

# 2. Launch the local dashboard at http://127.0.0.1:8765/
agentops serve

# 3. Inspect any stored trace from the CLI
agentops show <TRACE_ID>
```

If `python3 -m venv` is unavailable, `pip install -e ".[dev]"` still works.

Optional Grok key, read from the environment. Do not hardcode it.

```bash
export XAI_API_KEY="your_api_key"   # or GROK_API_KEY
```

If both are set, `XAI_API_KEY` is used.

Optional backend token:

```bash
export AGENTOPS_API_TOKEN="choose-a-long-random-token"
```

When this is set, SDK exporters, the CLI, and the dashboard must send `Authorization: Bearer <token>`.

## Features

| Capability | What it does |
| --- | --- |
| **Python SDK** | `@ops.trace`, `@ops.tool`, and `ops.span(...)` record nested spans for sync and async functions, including tool calls, latency, tokens, errors, and custom metadata. |
| **Evaluation runner** | Scores outputs with `ExactMatch`, `StructuredOutput`, `RuleCheck`, and an optional Grok judge when an API key is set. |
| **Stress & replay** | Injects `malformed_tool`, `slow_tool`, and `missing_key` failures and replays a stored trace with `agentops replay <TRACE_ID>`. |
| **Benchmark & regressions** | Runs a labeled or user-defined dataset across prompt versions and flags score regressions from real runs. |
| **Red team** | Runs adversarial cases and outputs replayable trace IDs. |
| **Failure analysis** | `agentops analyze <TRACE_ID>` prints observed trace facts and appends clearly labeled Grok hypotheses when a key is present. |
| **Insights** | Counts failure patterns and writes cost or latency recommendations from stored traces. |
| **Local dashboard** | Dark-mode UI covering Overview, Traces, Evaluations, Datasets, Benchmark, Red team, and Insights. |

## CLI commands

```bash
# Core tracing and inspection
agentops demo                                  # Run local agent, store trace + eval
agentops grok-demo                             # Run live Grok Responses API call
agentops serve                                 # Start dashboard on http://127.0.0.1:8765/
agentops show <TRACE_ID>                       # Print stored trace details

# Stress testing, replay, and analysis
agentops stress --scenario malformed_tool      # Tool returns a string instead of an object
agentops stress --scenario slow_tool           # Injects tool latency into the trace
agentops stress --scenario missing_key         # Simulates missing API credentials
agentops replay <TRACE_ID>                     # Re-run stored input + injected scenario
agentops analyze <TRACE_ID>                    # Observed trace facts (+ optional Grok hypotheses)

# Benchmarks and adversarial checks
agentops benchmark                             # Compare prompt versions and flag regressions
agentops redteam                               # Run adversarial inputs with replayable failures
```

The default bind address is `127.0.0.1`. Binding another host requires `AGENTOPS_API_TOKEN`, unless `AGENTOPS_ALLOW_INSECURE=1` is set for a trusted network.

Without a key, `agentops grok-demo` exits with a missing-credentials error. With a key, it calls the official Responses API.

`malformed_tool` makes the lookup tool return a string. The agent then fails when it expects an object. `slow_tool` delays the lookup and records the extra latency. `missing_key` hides any Grok key for that run and records the credential error. Replay uses the stored question. Stress traces replay the same injected scenario. Grok traces replay through the Grok demo when a key is present.

The default benchmark uses the labeled demo dataset: Estonia, France, and Japan. `prompt-v1` returns the city name. `prompt-v2` returns a full sentence. Each case stores a real trace. A later benchmark on the same dataset and prompt version is flagged if its mean score is worse than the previous run.

Create a user dataset from the dashboard Datasets page, or `POST /v1/datasets`. Then run a benchmark with `{"dataset_id": "..."}`. User-dataset scores still come from real executions of the local demo agent.

The red team tries unknown places, contractions, instruction overrides, empty or padded questions, punctuation changes, and a Unicode lookalike. The report lists every case and the failures, with `agentops replay TRACE_ID`.

## Failure analysis and insights

`agentops analyze TRACE_ID` writes observed facts from the stored trace: status, errors, spans, tool calls, latency, tokens when present, cost when present, and evaluation checks. If a Grok key is present, Grok adds hypotheses labeled as hypotheses. If no key is present, the command writes the factual part only.

The Insights page groups stored failures by error type, tool, and failed check, then lists recommendations derived from those traces.

## Docker

```bash
docker compose up --build
```

Compose publishes [http://127.0.0.1:8765/](http://127.0.0.1:8765/). The container stores SQLite data in the `agentops-data` volume. Set `AGENTOPS_API_TOKEN` before exposing the port beyond localhost.

## Python SDK

```python
from agentops import AgentOps, ExactMatch, RuleCheck, StructuredOutput, evaluate

ops = AgentOps()  # or AgentOps(endpoint="http://127.0.0.1:8765")

@ops.tool
def lookup_fact(question: str) -> str:
    return "Tallinn"

@ops.trace(name="capital-agent", metadata={"agent": "example"})
def run(question: str) -> str:
    ops.set_metadata(question=question)
    with ops.span("retrieve"):
        return lookup_fact(question)

answer = run("What is the capital of Estonia?")
trace_id = ops.last_trace.id

result = evaluate(
    {"answer": answer, "source": "demo-data"},
    [
        ExactMatch({"answer": "Tallinn", "source": "demo-data"}),
        StructuredOutput(["answer", "source"], types={"answer": str}),
        RuleCheck(lambda v: bool(v["answer"]), name="non_empty"),
    ],
)
print(trace_id, result.score, result.passed)
```

Async functions use the same decorators:

```python
@ops.trace(name="async-agent")
async def run_async(question: str) -> str:
    async with ops.span("retrieve"):
        return "Tallinn"
```

If the backend requires a token, set `AGENTOPS_API_TOKEN` in the client environment. Custom agents can attach usage with `ops.set_usage(...)` while a span is active.

## Architecture and storage

- **SQLite by default:** Traces, evaluations, datasets, benchmarks, red-team reports, and failure analyses are written to `.agentops/traces.db` so everything runs locally with zero external services.
- **Docker:** Run `docker compose up --build` to serve the dashboard on `http://127.0.0.1:8765/` backed by the `agentops-data` volume.
- **Grok adapter:** Uses the official Responses API with `XAI_API_KEY` (preferred) or `GROK_API_KEY`.
- See [ARCHITECTURE.md](ARCHITECTURE.md) for module layout and design notes.

## Grok

The adapter uses the official Responses API. Verified 20 December 2026:

- Official inference base URL: `https://api.grok.com/v1`
- Compatibility host that still answers: `https://api.x.ai/v1`
- Override with `AGENTOPS_GROK_BASE_URL`
- Model: `grok-4.7`
- Key: `XAI_API_KEY` or `GROK_API_KEY`

Sources:

- https://docs.grok.com/developers/rest-api-reference/inference
- https://docs.grok.com/developers/quickstart
- https://docs.grok.com/developers/models/grok-4.7
- https://docs.grok.com/developers/pricing
- https://docs.grok.com/developers/cost-tracking

Unauthenticated `GET /v1/models` and `POST /v1/responses` returned HTTP 401 on both hosts on 20 December 2026.

`grok-4.7` list prices on that date: $2.00 / 1M input tokens, $0.50 / 1M cached input tokens, $6.00 / 1M output tokens. Long-context rates apply to the whole request once the prompt reaches 200k tokens. If the response includes `usage.cost_in_usd_ticks`, that billed amount is stored as provider-reported cost. Otherwise the catalog estimate is stored and labeled as an estimate. Unknown model ids get no invented price.

## Development

```bash
pytest -q
```

## Not in this release

- Hosted multi-tenant auth and organizations
- Postgres
- Leaderboards
- Automatic instrumentation of third-party agent frameworks

## License

MIT. See [LICENSE](LICENSE).
