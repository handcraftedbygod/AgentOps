const app = document.getElementById("app");

function route() {
  const hash = location.hash.replace(/^#/, "") || "/";
  const parts = hash.split("/").filter(Boolean);
  setActive(parts[0] || "overview");
  if (parts[0] === "traces" && parts[1]) return renderTrace(parts[1]);
  if (parts[0] === "traces") return renderTraces();
  if (parts[0] === "evaluations" && parts[1]) return renderEvaluation(parts[1]);
  if (parts[0] === "evaluations") return renderEvaluations();
  if (parts[0] === "benchmark") return renderBenchmark();
  if (parts[0] === "redteam") return renderRedteam();
  return renderOverview();
}

function setActive(name) {
  document.querySelectorAll("nav a").forEach((link) => {
    link.classList.toggle("active", link.dataset.nav === name || (name === "overview" && link.dataset.nav === "overview"));
  });
}

async function api(path, options) {
  const response = await fetch(path, options);
  if (!response.ok) {
    const text = await response.text();
    throw new Error(`${response.status} ${text}`);
  }
  return response.json();
}

function pill(status) {
  const kind = status === "ok" || status === true ? "ok" : status === "error" || status === false ? "error" : "";
  return `<span class="pill ${kind}">${escapeHtml(String(status))}</span>`;
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

function fmtMs(value) {
  if (value === null || value === undefined) return "n/a";
  const number = Number(value);
  if (!Number.isFinite(number)) return "n/a";
  return `${number.toFixed(3)} ms`;
}

async function renderOverview() {
  app.innerHTML = `<p class="muted">Loading overview from the backend.</p>`;
  try {
    const data = await api("/v1/overview");
    const empty = data.trace_count === 0;
    app.innerHTML = `
      <h1>Overview</h1>
      <p class="muted">Counts come from traces and evaluations stored by the backend. Demo lookup rows are labeled demo data.</p>
      <div class="actions">
        <button data-run="demo">Run local demo</button>
        <button data-run="malformed_tool">Stress: malformed tool</button>
        <button data-run="slow_tool">Stress: slow tool</button>
        <button data-run="missing_key">Stress: missing key</button>
        <button data-run="benchmark">Run benchmark</button>
        <button data-run="redteam">Run red team</button>
      </div>
      <div class="row">
        <div class="card"><div class="label">Traces</div><div class="value">${data.trace_count}</div></div>
        <div class="card"><div class="label">Failed traces</div><div class="value">${data.error_count}</div></div>
        <div class="card"><div class="label">Evaluations</div><div class="value">${data.evaluation_count}</div></div>
        <div class="card"><div class="label">Failed evaluations</div><div class="value">${data.evaluation_fail_count}</div></div>
      </div>
      ${empty ? `<div class="panel empty">No traces stored yet. Run the local demo to record a real execution.</div>` : `
        <div class="panel">
          <h2>Recent traces</h2>
          ${traceTable(data.recent_traces)}
        </div>
        <div class="panel">
          <h2>Recent evaluations</h2>
          ${evalTable(data.recent_evaluations)}
        </div>`}
    `;
    bindRuns();
  } catch (err) {
    app.innerHTML = `<p class="error-text">${escapeHtml(err.message)}</p>`;
  }
}

async function renderTraces() {
  app.innerHTML = `<p class="muted">Loading traces.</p>`;
  try {
    const data = await api("/v1/traces?limit=100");
    app.innerHTML = `
      <h1>Traces</h1>
      <p class="muted">Each row is a stored execution.</p>
      <div class="panel">${data.traces.length ? traceTable(data.traces) : `<div class="empty">No traces stored yet.</div>`}</div>
    `;
  } catch (err) {
    app.innerHTML = `<p class="error-text">${escapeHtml(err.message)}</p>`;
  }
}

async function renderTrace(id) {
  app.innerHTML = `<p class="muted">Loading trace ${escapeHtml(id)}.</p>`;
  try {
    const trace = await api(`/v1/traces/${id}`);
    const spans = trace.spans || [];
    const total = trace.duration_ms || durationMs(trace.started_at, trace.ended_at) || 1;
    const tokens = tokenSummary(spans);
    app.innerHTML = `
      <h1>Trace explorer</h1>
      <p class="mono">${escapeHtml(trace.id)}</p>
      <div class="row">
        <div class="card"><div class="label">Status</div><div class="value">${pill(trace.status)}</div></div>
        <div class="card"><div class="label">Latency</div><div class="value">${fmtMs(trace.duration_ms ?? durationMs(trace.started_at, trace.ended_at))}</div></div>
        <div class="card"><div class="label">Spans</div><div class="value">${spans.length}</div></div>
        <div class="card"><div class="label">Tokens</div><div class="value" style="font-size:18px">${escapeHtml(tokens)}</div></div>
      </div>
      <div class="actions">
        <button id="replay">Replay with same input</button>
        <button id="analyze">Analyze failure</button>
      </div>
      <div class="panel">
        <h2>Metadata</h2>
        <pre>${escapeHtml(JSON.stringify(trace.metadata || {}, null, 2))}</pre>
        ${trace.metadata && trace.metadata.demo_data ? `<p class="note">This run used demo data.</p>` : ""}
      </div>
      ${trace.error ? `<div class="panel"><h2>Error</h2><pre class="error-text">${escapeHtml(JSON.stringify(trace.error, null, 2))}</pre></div>` : ""}
      <div class="panel">
        <h2>Timeline and nested spans</h2>
        <div class="timeline">
          ${spans.map((span) => spanCard(span, spans, total)).join("")}
        </div>
      </div>
      <div class="panel">
        <h2>Tool calls</h2>
        ${toolTable(spans)}
      </div>
      <div class="panel">
        <h2>Evaluations</h2>
        ${evalTable(trace.evaluations || [])}
      </div>
      <div class="panel" id="analysis-panel">
        <h2>Failure analysis</h2>
        ${analysisBlock(trace.analysis)}
      </div>
    `;
    document.getElementById("replay").onclick = async () => {
      const result = await api(`/v1/traces/${id}/replay`, { method: "POST" });
      location.hash = `#/traces/${result.trace_id}`;
    };
    document.getElementById("analyze").onclick = async () => {
      const analysis = await api(`/v1/traces/${id}/analyze`, { method: "POST" });
      document.getElementById("analysis-panel").innerHTML = `<h2>Failure analysis</h2>${analysisBlock(analysis)}`;
    };
  } catch (err) {
    app.innerHTML = `<p class="error-text">${escapeHtml(err.message)}</p>`;
  }
}

async function renderEvaluations() {
  app.innerHTML = `<p class="muted">Loading evaluations.</p>`;
  try {
    const data = await api("/v1/evaluations?limit=100");
    app.innerHTML = `
      <h1>Evaluations</h1>
      <p class="muted">Scores come from stored evaluation runs.</p>
      <div class="panel">${data.evaluations.length ? evalTable(data.evaluations) : `<div class="empty">No evaluations stored yet.</div>`}</div>
    `;
  } catch (err) {
    app.innerHTML = `<p class="error-text">${escapeHtml(err.message)}</p>`;
  }
}

async function renderEvaluation(id) {
  app.innerHTML = `<p class="muted">Loading evaluation.</p>`;
  try {
    const item = await api(`/v1/evaluations/${id}`);
    app.innerHTML = `
      <h1>Evaluation</h1>
      <p class="mono">${escapeHtml(item.id)}</p>
      <div class="row">
        <div class="card"><div class="label">Score</div><div class="value">${item.score}</div></div>
        <div class="card"><div class="label">Passed</div><div class="value">${pill(item.passed)}</div></div>
      </div>
      <p>Trace: ${item.trace_id ? `<a href="#/traces/${item.trace_id}">${escapeHtml(item.trace_id)}</a>` : "none"}</p>
      <div class="panel">
        <h2>Checks</h2>
        <table>
          <thead><tr><th>Name</th><th>Kind</th><th>Result</th><th>Score</th><th>Detail</th></tr></thead>
          <tbody>
            ${(item.checks || []).map((check) => `
              <tr>
                <td>${escapeHtml(check.name)}</td>
                <td>${escapeHtml(check.kind)}</td>
                <td>${check.skipped ? `<span class="pill skip">skipped</span>` : pill(check.passed)}</td>
                <td>${check.score}</td>
                <td>${escapeHtml(check.detail || "")}</td>
              </tr>`).join("")}
          </tbody>
        </table>
      </div>
    `;
  } catch (err) {
    app.innerHTML = `<p class="error-text">${escapeHtml(err.message)}</p>`;
  }
}

function traceTable(traces) {
  return `<table>
    <thead><tr><th>Trace</th><th>Name</th><th>Status</th><th>Latency</th><th>Spans</th><th>Started</th></tr></thead>
    <tbody>
      ${traces.map((trace) => `
        <tr>
          <td class="mono"><a href="#/traces/${trace.id}">${escapeHtml(trace.id.slice(0, 12))}</a></td>
          <td>${escapeHtml(trace.name)}</td>
          <td>${pill(trace.status)}</td>
          <td>${fmtMs(trace.duration_ms)}</td>
          <td>${trace.span_count}</td>
          <td>${escapeHtml(trace.started_at || "")}</td>
        </tr>`).join("")}
    </tbody>
  </table>`;
}

function evalTable(items) {
  if (!items.length) return `<div class="empty">No evaluations stored yet.</div>`;
  return `<table>
    <thead><tr><th>Evaluation</th><th>Trace</th><th>Score</th><th>Passed</th></tr></thead>
    <tbody>
      ${items.map((item) => `
        <tr>
          <td class="mono"><a href="#/evaluations/${item.id}">${escapeHtml(String(item.id).slice(0, 12))}</a></td>
          <td class="mono">${item.trace_id ? `<a href="#/traces/${item.trace_id}">${escapeHtml(item.trace_id.slice(0, 12))}</a>` : ""}</td>
          <td>${item.score}</td>
          <td>${pill(item.passed)}</td>
        </tr>`).join("")}
    </tbody>
  </table>`;
}

function spanCard(span, spans, total) {
  const depth = spanDepth(span, spans);
  const ms = span.duration_ms ?? durationMs(span.started_at, span.ended_at);
  const width = Math.max(2, Math.min(100, ((ms || 0) / total) * 100));
  const barClass = span.status === "error" ? "error" : span.kind === "tool" ? "tool" : "";
  return `<div class="span" style="margin-left:${depth * 18}px">
    <div class="span-head">
      <div><span class="pill ${span.kind === "tool" ? "tool" : ""}">${escapeHtml(span.kind)}</span> ${escapeHtml(span.name)}</div>
      <div>${pill(span.status)} ${fmtMs(ms)}</div>
    </div>
    <div class="bar-wrap"><div class="bar ${barClass}" style="width:${width}%"></div></div>
    ${span.error ? `<pre class="error-text">${escapeHtml(span.error.type + ": " + span.error.message)}</pre>` : ""}
  </div>`;
}

function toolTable(spans) {
  const tools = spans.filter((span) => span.kind === "tool");
  if (!tools.length) return `<div class="empty">No tool calls recorded on this trace.</div>`;
  return `<table>
    <thead><tr><th>Tool</th><th>Status</th><th>Latency</th><th>Input</th><th>Output</th></tr></thead>
    <tbody>
      ${tools.map((span) => `
        <tr>
          <td>${escapeHtml(span.name)}</td>
          <td>${pill(span.status)}</td>
          <td>${fmtMs(span.duration_ms ?? durationMs(span.started_at, span.ended_at))}</td>
          <td><pre>${escapeHtml(JSON.stringify(span.input, null, 2))}</pre></td>
          <td><pre>${escapeHtml(JSON.stringify(span.output, null, 2))}</pre></td>
        </tr>`).join("")}
    </tbody>
  </table>`;
}

function analysisBlock(analysis) {
  if (!analysis) return `<p class="muted">No analysis stored yet. Run Analyze failure to write observed facts from this trace.</p>`;
  return `
    <p class="note">${escapeHtml(analysis.hypotheses_note || "")}</p>
    <h3>Observed facts</h3>
    <ul class="facts">${(analysis.facts || []).map((fact) => `<li>${escapeHtml(fact)}</li>`).join("")}</ul>
    <h3>Hypotheses</h3>
    ${(analysis.hypotheses || []).length
      ? `<ul class="hyps">${analysis.hypotheses.map((item) => `<li>${escapeHtml(item)}</li>`).join("")}</ul>`
      : `<p class="muted">No hypotheses. ${analysis.hypotheses_status === "skipped_no_key" ? "Grok was not called because no key is present." : ""}</p>`}
  `;
}

function tokenSummary(spans) {
  let input = 0;
  let output = 0;
  let found = false;
  for (const span of spans) {
    const usage = (span.metadata && span.metadata.usage) || (span.output && span.output.usage);
    if (!usage) continue;
    found = true;
    input += Number(usage.input_tokens || usage.prompt_tokens || 0);
    output += Number(usage.output_tokens || usage.completion_tokens || 0);
  }
  return found ? `${input} in / ${output} out` : "none recorded";
}

function spanDepth(span, spans) {
  let depth = 0;
  let parent = span.parent_id;
  const byId = Object.fromEntries(spans.map((item) => [item.id, item]));
  while (parent && byId[parent]) {
    depth += 1;
    parent = byId[parent].parent_id;
  }
  return depth;
}

function durationMs(start, end) {
  if (!start || !end) return null;
  const ms = Date.parse(end) - Date.parse(start);
  return Number.isFinite(ms) ? Math.round(ms * 1000) / 1000 : null;
}

async function renderBenchmark() {
  app.innerHTML = `<p class="muted">Loading stored benchmarks.</p>`;
  try {
    const data = await api("/v1/benchmarks");
    const latest = (data.benchmarks || [])[0];
    app.innerHTML = `
      <h1>Benchmark</h1>
      <p class="muted">The same demo dataset is run against two local prompt versions. Scores, latency, and failures come from real traces.</p>
      <div class="actions"><button id="run-benchmark">Run benchmark</button></div>
      ${latest ? benchmarkBlock(latest) : `<div class="panel empty">No benchmark stored yet.</div>`}
    `;
    document.getElementById("run-benchmark").onclick = async () => {
      await api("/v1/benchmark", { method: "POST" });
      renderBenchmark();
    };
  } catch (err) {
    app.innerHTML = `<p class="error-text">${escapeHtml(err.message)}</p>`;
  }
}

async function renderRedteam() {
  app.innerHTML = `<p class="muted">Loading stored red team reports.</p>`;
  try {
    const data = await api("/v1/redteam");
    const latest = (data.reports || [])[0];
    app.innerHTML = `
      <h1>Red team</h1>
      <p class="muted">Adversarial cases run against the local demo agent. Failures link to real traces that can be replayed.</p>
      <div class="actions"><button id="run-redteam">Run red team</button></div>
      ${latest ? redteamBlock(latest) : `<div class="panel empty">No red team report stored yet.</div>`}
    `;
    document.getElementById("run-redteam").onclick = async () => {
      await api("/v1/redteam", { method: "POST" });
      renderRedteam();
    };
  } catch (err) {
    app.innerHTML = `<p class="error-text">${escapeHtml(err.message)}</p>`;
  }
}

function benchmarkBlock(item) {
  const grok = item.grok || {};
  return `
    <div class="panel">
      <p>${escapeHtml(item.note || "")}</p>
      <p class="mono">${escapeHtml(item.id)}</p>
      ${(item.local || []).map((prompt) => `
        <h2>${escapeHtml(prompt.prompt_version)}</h2>
        <p>${escapeHtml(prompt.instruction || "")}</p>
        <p>score ${prompt.mean_score} · latency ${fmtMs(prompt.mean_latency_ms)} · failures ${prompt.failure_count}</p>
        ${prompt.regression && prompt.regression.regressed ? `<p class="error-text">Regression: score ${prompt.regression.score} is worse than previous ${prompt.regression.previous_score}.</p>` : `<p class="muted">Regression: ${prompt.regression && prompt.regression.previous_score !== null && prompt.regression.previous_score !== undefined ? "no" : "no previous run"}</p>`}
        <table>
          <thead><tr><th>Case</th><th>Score</th><th>Latency</th><th>Status</th><th>Trace</th></tr></thead>
          <tbody>
            ${(prompt.cases || []).map((row) => `
              <tr>
                <td>${escapeHtml(row.case_id)}</td>
                <td>${row.score}</td>
                <td>${fmtMs(row.latency_ms)}</td>
                <td>${pill(row.status)}</td>
                <td class="mono"><a href="#/traces/${row.trace_id}">${escapeHtml(String(row.trace_id).slice(0, 12))}</a></td>
              </tr>`).join("")}
          </tbody>
        </table>
      `).join("")}
      <h2>Grok comparison</h2>
      <p>${escapeHtml(grok.status === "not_run" ? grok.reason : `Grok score ${grok.mean_score}, latency ${fmtMs(grok.mean_latency_ms)}, failures ${grok.failure_count}`)}</p>
    </div>
  `;
}

function redteamBlock(report) {
  return `
    <div class="panel">
      <p>${escapeHtml(report.note || "")}</p>
      <p>failures ${report.failure_count} of ${report.case_count}</p>
      <table>
        <thead><tr><th>Case</th><th>Question</th><th>Status</th><th>Trace</th><th>Reproduce</th></tr></thead>
        <tbody>
          ${(report.failures || []).map((row) => `
            <tr>
              <td>${escapeHtml(row.case_id)}</td>
              <td>${escapeHtml(row.question || "(empty)")}</td>
              <td>${pill(row.status)}</td>
              <td class="mono"><a href="#/traces/${row.trace_id}">${escapeHtml(String(row.trace_id).slice(0, 12))}</a></td>
              <td class="mono">${escapeHtml((row.replay && row.replay.command) || "")}</td>
            </tr>`).join("")}
        </tbody>
      </table>
    </div>
  `;
}

function bindRuns() {
  document.querySelectorAll("[data-run]").forEach((button) => {
    button.onclick = async () => {
      button.disabled = true;
      try {
        const kind = button.dataset.run;
        if (kind === "benchmark") {
          await api("/v1/benchmark", { method: "POST" });
          location.hash = "#/benchmark";
          return;
        }
        if (kind === "redteam") {
          await api("/v1/redteam", { method: "POST" });
          location.hash = "#/redteam";
          return;
        }
        const result = kind === "demo"
          ? await api("/v1/demo", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" })
          : await api(`/v1/stress/${kind}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
        location.hash = `#/traces/${result.trace_id}`;
      } catch (err) {
        alert(err.message);
      } finally {
        button.disabled = false;
      }
    };
  });
}

window.addEventListener("hashchange", route);
route();
