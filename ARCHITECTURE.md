# Architecture note

This slice records real traces, stores them, scores outputs, and shows that data in the dashboard.

## Keep

- Python SDK as the source of traces
- FastAPI ingest and read APIs
- Evaluation runner for exact match, structured output, rules, and a Grok judge when a key exists
- Official Grok Responses API, with keys only from the environment
- Dashboard pages that read stored traces, evaluations, benchmarks, and red team reports
- Stress injection and replay with the same input
- Failure analysis that keeps observed facts separate from Grok hypotheses
- Dataset benchmark across two local prompt versions, plus Grok when a key exists
- Regression flag against the previous run on the same dataset

## Later

- Postgres, if the demo needs concurrent writers or hosted storage
- Leaderboards, only after the dashboard continues to read real runs

Do not add demo telemetry that was not produced by an execution. Label any remaining demo datasets as demo data.
