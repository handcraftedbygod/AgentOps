# Architecture note

AgentOps records real traces, stores them, scores outputs, and shows that data in the dashboard.

## Keep

- Python SDK as the source of traces, including async functions
- FastAPI ingest and read APIs, with optional bearer-token auth
- Evaluation runner for exact match, structured output, rules, and a Grok judge when a key exists
- Official Grok Responses API at `https://api.grok.com/v1`, with keys only from the environment
- Dashboard pages that read stored traces, evaluations, datasets, benchmarks, red team reports, and insights
- Stress injection and replay with the same input
- Failure analysis that keeps observed facts separate from Grok hypotheses
- Dataset benchmark across two local prompt versions, plus Grok when a key exists
- User-defined datasets scored from real executions
- Failure patterns and recommendations computed from stored traces
- Regression flag against the previous run on the same dataset
- Provider-reported cost when the API returns `cost_in_usd_ticks`, otherwise a labeled catalog estimate

## Later

- Postgres, if the demo needs concurrent writers or hosted storage
- Multi-tenant auth and organizations
- Leaderboards, only after the dashboard continues to read real runs
- Framework auto-instrumentation

Do not add demo telemetry that was not produced by an execution. Label any remaining demo datasets as demo data.
