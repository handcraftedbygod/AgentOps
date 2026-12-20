# AgentOps

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
![Stack: FastAPI · SQLite](https://img.shields.io/badge/stack-FastAPI%20%C2%B7%20SQLite-informational)

**Trace real agent executions, store spans and tool calls in SQLite, score outputs with deterministic and LLM checks, and inspect everything in a local dark-mode dashboard.**

![Animated demo of agentops running a traced local execution with nested spans and evaluation checks, followed by a malformed tool stress scenario](docs/assets/demo.gif)

---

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

Optionally set a Grok API key to enable `agentops grok-demo`, LLM-as-judge scoring, and Grok failure hypotheses:

```bash
export XAI_API_KEY="your_api_key"   # or GROK_API_KEY
```

---

## Features

| Capability | What it does |
| --- | --- |
| **Python SDK** | `@ops.trace`, `@ops.tool`, and `ops.span(...)` record nested spans, tool calls, latency, tokens, errors, and custom metadata. |
| **Evaluation runner** | Scores outputs with `ExactMatch`, `StructuredOutput`, `RuleCheck`, and an optional Grok judge when an API key is set. |
| **Stress & replay** | Injects `malformed_tool`, `slow_tool`, and `missing_key` failures and replays any stored trace with `agentops replay <TRACE_ID>`. |
| **Benchmark & regressions** | Runs a labeled dataset across prompt versions (`prompt-v1`, `prompt-v2`, and Grok when configured) and flags score regressions. |
| **Red team** | Runs adversarial cases (unknown place, contraction, instruction override, empty input) and outputs replayable trace IDs. |
| **Failure analysis** | `agentops analyze <TRACE_ID>` prints observed trace facts and appends clearly labeled Grok hypotheses when a key is present. |
| **Local dashboard** | Dark-mode FastAPI web UI covering Overview, Traces (timeline, nested spans, tool calls, errors), Evaluations, Benchmark, and Red team. |

---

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

---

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

---

## Architecture & storage

- **SQLite by default:** Traces, evaluations, benchmarks, red-team reports, and failure analyses are written to `.agentops/traces.db` so everything runs locally with zero external services.
- **Docker:** Run `docker compose up --build` to serve the dashboard on `http://127.0.0.1:8765/` backed by the `agentops-data` volume.
- **Grok adapter:** Uses the official Responses API (`https://api.grok.com/v1`, model `grok-4.7`) with `XAI_API_KEY` (preferred) or `GROK_API_KEY`.
- See [ARCHITECTURE.md](ARCHITECTURE.md) for module layout and design notes.

---

## Development

```bash
pytest -q
```

## License

MIT. See [LICENSE](LICENSE).
