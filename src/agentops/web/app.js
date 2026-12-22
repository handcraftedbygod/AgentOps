const app = document.getElementById("app");
const crumb = document.getElementById("crumb");
const authSlot = document.getElementById("auth-slot");
let routeSeq = 0;
let selectedSpanId = null;

function route() {
  const hash = location.hash.replace(/^#/, "") || "/";
  const parts = hash.split("/").filter(Boolean);
  setActive(parts[0] || "overview");
  crumb.textContent = breadcrumb(parts);
  const seq = ++routeSeq;
  if (parts[0] === "traces" && parts[1]) return renderTrace(parts[1], seq);
  if (parts[0] === "traces") return renderTraces(seq);
  if (parts[0] === "evaluations" && parts[1]) return renderEvaluation(parts[1], seq);
  if (parts[0] === "evaluations") return renderEvaluations(seq);
  if (parts[0] === "datasets") return renderDatasets(seq);
  if (parts[0] === "benchmark" && parts[1]) return renderBenchmark(seq, parts[1]);
  if (parts[0] === "benchmark") return renderBenchmark(seq);
  if (parts[0] === "redteam" && parts[1]) return renderRedteam(seq, parts[1]);
  if (parts[0] === "redteam") return renderRedteam(seq);
  if (parts[0] === "insights") return renderInsights(seq);
  return renderOverview(seq);
}

function breadcrumb(parts) {
  if (!parts.length) return "Overview";
  return parts.map((part) => decodeURIComponent(part)).join(" / ");
}

function setActive(name) {
  document.querySelectorAll(".sidebar nav a").forEach((link) => {
    const active = link.dataset.nav === name || (name === "overview" && link.dataset.nav === "overview");
    link.classList.toggle("active", active);
    if (active) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
}

function token() {
  return sessionStorage.getItem("agentops_token") || "";
}

function authHeaders(extra) {
  const headers = Object.assign({}, extra || {});
  if (token()) headers.Authorization = `Bearer ${token()}`;
  return headers;
}

async function api(path, options) {
  const opts = Object.assign({}, options || {});
  opts.headers = authHeaders(opts.headers);
  const response = await fetch(path, opts);
  if (response.status === 401) {
    renderAuthPrompt();
    throw new Error("Unauthorized. Enter the API token to continue.");
  }
  if (!response.ok) {
    const text = await response.text();
    throw new Error(`${response.status} ${text}`);
  }
  return response.json();
}

function renderAuthPrompt() {
  authSlot.innerHTML = `
    <form class="auth-box" id="auth-form">
      <input id="auth-token" type="password" placeholder="API token" autocomplete="off">
      <button type="submit">Unlock</button>
    </form>
  `;
  document.getElementById("auth-form").onsubmit = (event) => {
    event.preventDefault();
    sessionStorage.setItem("agentops_token", document.getElementById("auth-token").value.trim());
    route();
  };
}

function pill(status) {
  const kind = status === "ok" || status === true ? "ok" : status === "error" || status === false ? "error" : "";
  return `<span class="pill ${kind}">${escapeHtml(String(status))}</span>`;
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function hrefId(value) {
  return encodeURIComponent(String(value || ""));
}

function fmtMs(value) {
  if (value === null || value === undefined) return "n/a";
  const number = Number(value);
  if (!Number.isFinite(number)) return "n/a";
  return `${number.toFixed(3)} ms`;
}

function fmtCost(value, source) {
  if (value === null || value === undefined) return "none recorded";
  const label = source === "provider" ? "provider" : source === "estimate" ? "estimated" : "";
  return `$${Number(value).toFixed(6)}${label ? ` · ${label}` : ""}`;
}

function loading(message) {
  app.innerHTML = `<p class="muted">${escapeHtml(message)}</p>`;
}

function fail(err, retry) {
  app.innerHTML = `
    <div class="panel">
      <p class="error-text">${escapeHtml(err.message)}</p>
      <button id="retry">Retry</button>
    </div>
  `;
  document.getElementById("retry").onclick = retry;
}

function stillCurrent(seq) {
  return seq === routeSeq;
}

async function renderOverview(seq) {
  loading("Loading overview from the backend.");
  try {
    const data = await api("/v1/overview");
    if (!stillCurrent(seq)) return;
    const empty = data.trace_count === 0;
    const passRate = data.evaluation_count
      ? `${Math.round((data.evaluation_pass_count / data.evaluation_count) * 100)}%`
      : "n/a";
    const recs = ((data.recommendations || {}).recommendations || []).slice(0, 3);
    app.innerHTML = `
      <h1>Overview</h1>
      <p class="muted lead">Counts, traces, and recommendations come from stored executions. Demo lookup rows are labeled demo data.</p>
      <div class="actions">
        <button class="primary" data-run="demo">Run local demo</button>
        <button data-run="malformed_tool">Stress: malformed tool</button>
        <button data-run="slow_tool">Stress: slow tool</button>
        <button data-run="missing_key">Stress: missing key</button>
        <button data-run="benchmark">Run benchmark</button>
        <button data-run="redteam">Run red team</button>
      </div>
      <div id="run-status"></div>
      <div class="row">
        <div class="card"><div class="label">Traces</div><div class="value">${escapeHtml(data.trace_count)}</div></div>
        <div class="card"><div class="label">Failed traces</div><div class="value">${escapeHtml(data.error_count)}</div></div>
        <div class="card"><div class="label">Evaluations</div><div class="value">${escapeHtml(data.evaluation_count)}</div></div>
        <div class="card"><div class="label">Eval pass rate</div><div class="value">${escapeHtml(passRate)}</div></div>
      </div>
      ${empty ? `<div class="panel empty">No traces stored yet. Run the local demo to record a real execution.</div>` : `
        <div class="panel">
          <div class="panel-head"><h2>Recent traces</h2><a href="#/traces">View all</a></div>
          ${traceTable(data.recent_traces)}
        </div>
        <div class="panel">
          <div class="panel-head"><h2>Recent evaluations</h2><a href="#/evaluations">View all</a></div>
          ${evalTable(data.recent_evaluations)}
        </div>`}
      ${data.latest_benchmark ? `<div class="panel"><h2>Latest benchmark</h2><p><a href="#/benchmark/${hrefId(data.latest_benchmark.id)}">${escapeHtml(data.latest_benchmark.id)}</a> · ${escapeHtml(data.latest_benchmark.dataset_label || "")}</p></div>` : ""}
      ${recs.length ? `<div class="panel"><h2>Recommendations from stored traces</h2>${recs.map(recCard).join("")}<p><a href="#/insights">Open insights</a></p></div>` : ""}
    `;
    bindRuns();
  } catch (err) {
    if (stillCurrent(seq)) fail(err, () => renderOverview(seq));
  }
}

async function renderTraces(seq) {
  loading("Loading traces.");
  try {
    const data = await api("/v1/traces?limit=200");
    if (!stillCurrent(seq)) return;
    app.innerHTML = `
      <h1>Traces</h1>
      <p class="muted">Each row is a stored execution from an instrumented agent or the built-in demo.</p>
      <div class="filters">
        <input id="trace-q" placeholder="Filter by name, id, or error">
        <select id="trace-status">
          <option value="">All statuses</option>
          <option value="ok">ok</option>
          <option value="error">error</option>
        </select>
      </div>
      <div class="panel" id="trace-list">${data.traces.length ? traceTable(data.traces) : `<div class="empty">No traces stored yet.</div>`}</div>
    `;
    const apply = () => {
      const q = document.getElementById("trace-q").value.trim().toLowerCase();
      const status = document.getElementById("trace-status").value;
      const filtered = data.traces.filter((trace) => {
        const hay = `${trace.id} ${trace.name} ${trace.error_type || ""} ${JSON.stringify(trace.metadata || {})}`.toLowerCase();
        return (!q || hay.includes(q)) && (!status || trace.status === status);
      });
      document.getElementById("trace-list").innerHTML = filtered.length ? traceTable(filtered) : `<div class="empty">No traces match this filter.</div>`;
    };
    document.getElementById("trace-q").oninput = apply;
    document.getElementById("trace-status").onchange = apply;
  } catch (err) {
    if (stillCurrent(seq)) fail(err, () => renderTraces(seq));
  }
}

async function renderTrace(id, seq) {
  loading(`Loading trace ${id}.`);
  try {
    const trace = await api(`/v1/traces/${encodeURIComponent(id)}`);
    if (!stillCurrent(seq)) return;
    const spans = [...(trace.spans || [])].sort((a, b) => String(a.started_at).localeCompare(String(b.started_at)));
    const total = trace.duration_ms || durationMs(trace.started_at, trace.ended_at) || 1;
    const tokens = tokenSummary(spans);
    const cost = trace.cost || {};
    selectedSpanId = spans[0] ? spans[0].id : null;
    app.innerHTML = `
      <p class="muted"><a href="#/traces">Traces</a> / ${escapeHtml(trace.name)}</p>
      <h1>${escapeHtml(trace.name)}</h1>
      <p class="mono">${escapeHtml(trace.id)}</p>
      <div class="row">
        <div class="card"><div class="label">Status</div><div class="value">${pill(trace.status)}</div></div>
        <div class="card"><div class="label">Latency</div><div class="value">${fmtMs(trace.duration_ms ?? durationMs(trace.started_at, trace.ended_at))}</div></div>
        <div class="card"><div class="label">Spans</div><div class="value">${spans.length}</div></div>
        <div class="card"><div class="label">Tokens</div><div class="value compact">${escapeHtml(tokens)}</div></div>
        <div class="card"><div class="label">Cost</div><div class="value compact">${escapeHtml(fmtCost(cost.cost_usd, cost.cost_source))}</div></div>
      </div>
      <div class="actions">
        <button id="replay">Replay with same input</button>
        <button id="analyze">Analyze failure</button>
      </div>
      <div id="trace-status"></div>
      <div class="split">
        <div class="panel">
          <h2>Waterfall</h2>
          <p class="muted">Bars are aligned to the trace start. Nested depth is preserved on small screens.</p>
          <div class="timeline">
            ${spans.map((span) => spanCard(span, spans, trace, total)).join("")}
          </div>
        </div>
        <div class="panel" id="span-inspector">${spanInspector(spans.find((span) => span.id === selectedSpanId))}</div>
      </div>
      <div class="panel">
        <h2>Input and output</h2>
        <h3>Input</h3>
        <pre>${escapeHtml(JSON.stringify(trace.input, null, 2))}</pre>
        <h3>Output</h3>
        <pre>${escapeHtml(JSON.stringify(trace.output, null, 2))}</pre>
      </div>
      <div class="panel">
        <h2>Metadata</h2>
        <pre>${escapeHtml(JSON.stringify(trace.metadata || {}, null, 2))}</pre>
        ${trace.metadata && trace.metadata.demo_data ? `<p class="note">This run used demo data.</p>` : ""}
      </div>
      ${trace.error ? `<div class="panel"><h2>Error</h2><pre class="error-text">${escapeHtml(JSON.stringify(trace.error, null, 2))}</pre></div>` : ""}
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
    applyWaterfall();
    bindSpanClicks(spans);
    document.getElementById("replay").onclick = () => runAction("replay", async () => {
      const result = await api(`/v1/traces/${encodeURIComponent(id)}/replay`, { method: "POST" });
      location.hash = `#/traces/${result.trace_id}`;
    });
    document.getElementById("analyze").onclick = () => runAction("analyze", async () => {
      const analysis = await api(`/v1/traces/${encodeURIComponent(id)}/analyze`, { method: "POST" });
      document.getElementById("analysis-panel").innerHTML = `<h2>Failure analysis</h2>${analysisBlock(analysis)}`;
    });
  } catch (err) {
    if (stillCurrent(seq)) fail(err, () => renderTrace(id, seq));
  }
}

function applyWaterfall() {
  document.querySelectorAll(".span[data-depth]").forEach((node) => {
    const depth = Number(node.dataset.depth || 0);
    node.style.marginLeft = `${depth * 16}px`;
    node.style.borderLeft = depth ? "3px solid var(--line)" : "3px solid transparent";
  });
  document.querySelectorAll(".bar[data-width]").forEach((node) => {
    node.style.left = `${Number(node.dataset.offset || 0)}%`;
    node.style.width = `${Number(node.dataset.width || 0)}%`;
  });
}

function bindSpanClicks(spans) {
  document.querySelectorAll("[data-span]").forEach((node) => {
    node.onclick = () => {
      selectedSpanId = node.dataset.span;
      document.querySelectorAll("[data-span]").forEach((item) => item.classList.toggle("selected", item.dataset.span === selectedSpanId));
      const span = spans.find((item) => item.id === selectedSpanId);
      document.getElementById("span-inspector").innerHTML = spanInspector(span);
    };
  });
}

async function renderEvaluations(seq) {
  loading("Loading evaluations.");
  try {
    const data = await api("/v1/evaluations?limit=200");
    if (!stillCurrent(seq)) return;
    app.innerHTML = `
      <h1>Evaluations</h1>
      <p class="muted">Scores come from stored evaluation runs.</p>
      <div class="panel">${data.evaluations.length ? evalTable(data.evaluations) : `<div class="empty">No evaluations stored yet.</div>`}</div>
    `;
  } catch (err) {
    if (stillCurrent(seq)) fail(err, () => renderEvaluations(seq));
  }
}

async function renderEvaluation(id, seq) {
  loading("Loading evaluation.");
  try {
    const item = await api(`/v1/evaluations/${encodeURIComponent(id)}`);
    if (!stillCurrent(seq)) return;
    app.innerHTML = `
      <h1>Evaluation</h1>
      <p class="mono">${escapeHtml(item.id)}</p>
      <div class="row">
        <div class="card"><div class="label">Score</div><div class="value">${escapeHtml(item.score)}</div></div>
        <div class="card"><div class="label">Passed</div><div class="value">${pill(item.passed)}</div></div>
      </div>
      <p>Trace: ${item.trace_id ? `<a href="#/traces/${hrefId(item.trace_id)}">${escapeHtml(item.trace_id)}</a>` : "none"}</p>
      <div class="panel">
        <h2>Output and expected</h2>
        <h3>Output</h3>
        <pre>${escapeHtml(JSON.stringify(item.output, null, 2))}</pre>
        <h3>Expected</h3>
        <pre>${escapeHtml(JSON.stringify(item.expected, null, 2))}</pre>
      </div>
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
                <td>${escapeHtml(check.score)}</td>
                <td>${escapeHtml(check.detail || "")}</td>
              </tr>`).join("")}
          </tbody>
        </table>
      </div>
    `;
  } catch (err) {
    if (stillCurrent(seq)) fail(err, () => renderEvaluation(id, seq));
  }
}

async function renderDatasets(seq) {
  loading("Loading datasets.");
  try {
    const data = await api("/v1/datasets");
    if (!stillCurrent(seq)) return;
    app.innerHTML = `
      <h1>Datasets</h1>
      <p class="muted lead">The built-in dataset is labeled demo data. User datasets are stored by the backend and scored from real executions of the local demo agent.</p>
      <div class="panel">
        <h2>Stored datasets</h2>
        <table>
          <thead><tr><th>Name</th><th>Id</th><th>Cases</th><th>Label</th><th></th></tr></thead>
          <tbody>
            ${(data.datasets || []).map((item) => `
              <tr>
                <td>${escapeHtml(item.name)}</td>
                <td class="mono">${escapeHtml(item.id)}</td>
                <td>${(item.cases || []).length}</td>
                <td>${escapeHtml(item.label || "")}</td>
                <td><button data-bench="${escapeHtml(item.id)}">Benchmark</button></td>
              </tr>`).join("")}
          </tbody>
        </table>
      </div>
      <div class="panel">
        <h2>Add a user dataset</h2>
        <p class="muted">JSON with name and cases. Each case needs a question and optional expected_answer.</p>
        <textarea id="dataset-json">{
  "name": "My capitals",
  "cases": [
    {"id": "estonia", "question": "What is the capital of Estonia?", "expected_answer": "Tallinn"}
  ]
}</textarea>
        <div class="actions"><button class="primary" id="save-dataset">Save dataset</button></div>
        <div id="dataset-status"></div>
      </div>
    `;
    document.getElementById("save-dataset").onclick = async () => {
      const status = document.getElementById("dataset-status");
      try {
        const payload = JSON.parse(document.getElementById("dataset-json").value);
        await api("/v1/datasets", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
        renderDatasets(seq);
      } catch (err) {
        status.innerHTML = `<p class="error-text">${escapeHtml(err.message)}</p>`;
      }
    };
    document.querySelectorAll("[data-bench]").forEach((button) => {
      button.onclick = async () => {
        button.disabled = true;
        try {
          const result = await api("/v1/benchmark", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ dataset_id: button.dataset.bench }),
          });
          location.hash = `#/benchmark/${result.id}`;
        } catch (err) {
          alert(err.message);
        } finally {
          button.disabled = false;
        }
      };
    });
  } catch (err) {
    if (stillCurrent(seq)) fail(err, () => renderDatasets(seq));
  }
}

async function renderInsights(seq) {
  loading("Loading insights from stored traces.");
  try {
    const data = await api("/v1/insights");
    if (!stillCurrent(seq)) return;
    const patterns = data.patterns || {};
    const recs = (data.recommendations || {}).recommendations || [];
    app.innerHTML = `
      <h1>Insights</h1>
      <p class="muted lead">${escapeHtml((data.recommendations || {}).note || patterns.note || "")}</p>
      <div class="row">
        <div class="card"><div class="label">Sampled traces</div><div class="value">${escapeHtml(patterns.trace_sample_size || 0)}</div></div>
        <div class="card"><div class="label">Error traces</div><div class="value">${escapeHtml(patterns.error_trace_count || 0)}</div></div>
        <div class="card"><div class="label">Failed evaluations</div><div class="value">${escapeHtml(patterns.failed_evaluation_count || 0)}</div></div>
      </div>
      <div class="panel">
        <h2>Failure patterns</h2>
        ${patternTable("Error type", patterns.by_error_type)}
        ${patternTable("Failing tools", patterns.by_tool)}
        ${patternTable("Failed checks", patterns.failed_checks)}
      </div>
      <div class="panel">
        <h2>Recommendations</h2>
        ${recs.length ? recs.map(recCard).join("") : `<div class="empty">No recommendations yet. Record traces first.</div>`}
      </div>
    `;
  } catch (err) {
    if (stillCurrent(seq)) fail(err, () => renderInsights(seq));
  }
}

function patternTable(title, rows) {
  if (!rows || !rows.length) return `<p class="muted">${escapeHtml(title)}: none in the current sample.</p>`;
  return `<h3>${escapeHtml(title)}</h3><table><thead><tr><th>Key</th><th>Count</th></tr></thead><tbody>
    ${rows.map((row) => `<tr><td>${escapeHtml(row.key)}</td><td>${escapeHtml(row.count)}</td></tr>`).join("")}
  </tbody></table>`;
}

function recCard(item) {
  return `<div class="banner"><strong>${escapeHtml(item.title)}</strong><p class="muted">${escapeHtml(item.detail)}</p></div>`;
}

function traceTable(traces) {
  return `<table>
    <thead><tr><th>Trace</th><th>Name</th><th>Status</th><th>Latency</th><th>Cost</th><th>Spans</th><th>Started</th></tr></thead>
    <tbody>
      ${traces.map((trace) => `
        <tr>
          <td class="mono"><a href="#/traces/${hrefId(trace.id)}">${escapeHtml(trace.id.slice(0, 12))}</a></td>
          <td>${escapeHtml(trace.name)}</td>
          <td>${pill(trace.status)}</td>
          <td>${fmtMs(trace.duration_ms)}</td>
          <td>${escapeHtml(fmtCost(trace.cost_usd, trace.cost_source))}</td>
          <td>${escapeHtml(trace.span_count)}</td>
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
          <td class="mono"><a href="#/evaluations/${hrefId(item.id)}">${escapeHtml(String(item.id).slice(0, 12))}</a></td>
          <td class="mono">${item.trace_id ? `<a href="#/traces/${hrefId(item.trace_id)}">${escapeHtml(item.trace_id.slice(0, 12))}</a>` : ""}</td>
          <td>${escapeHtml(item.score)}</td>
          <td>${pill(item.passed)}</td>
        </tr>`).join("")}
    </tbody>
  </table>`;
}

function spanCard(span, spans, trace, total) {
  const depth = spanDepth(span, spans);
  const ms = span.duration_ms ?? durationMs(span.started_at, span.ended_at);
  const start = Date.parse(trace.started_at);
  const spanStart = Date.parse(span.started_at);
  const offset = Number.isFinite(start) && Number.isFinite(spanStart) ? Math.max(0, ((spanStart - start) / total) * 100) : 0;
  const width = Math.max(1.5, Math.min(100 - offset, ((ms || 0) / total) * 100));
  const barClass = span.status === "error" ? "error" : span.kind === "tool" ? "tool" : span.kind === "llm" ? "llm" : "";
  return `<div class="span ${span.id === selectedSpanId ? "selected" : ""}" data-span="${escapeHtml(span.id)}" data-depth="${depth}">
    <div class="span-head">
      <div><span class="pill ${span.kind === "tool" ? "tool" : span.kind === "llm" ? "llm" : ""}">${escapeHtml(span.kind)}</span> ${escapeHtml(span.name)}</div>
      <div>${pill(span.status)} ${fmtMs(ms)}</div>
    </div>
    <div class="bar-wrap"><div class="bar ${barClass}" data-offset="${offset}" data-width="${width}"></div></div>
    ${span.error ? `<pre class="error-text">${escapeHtml(span.error.type + ": " + span.error.message)}</pre>` : ""}
  </div>`;
}

function spanInspector(span) {
  if (!span) return `<h2>Span</h2><p class="muted">Select a span in the waterfall.</p>`;
  const usage = (span.metadata && span.metadata.usage) || (span.output && span.output.usage) || null;
  const meta = span.metadata || {};
  const output = span.output && typeof span.output === "object" ? span.output : {};
  const costValue = meta.cost_usd ?? meta.provider_cost_usd ?? meta.estimated_cost_usd ?? output.cost_usd ?? output.provider_cost_usd ?? output.estimated_cost_usd;
  const costSource = meta.cost_source || output.cost_source;
  return `
    <h2>Span inspector</h2>
    <p><span class="pill">${escapeHtml(span.kind)}</span> ${escapeHtml(span.name)}</p>
    <p>${pill(span.status)} · ${fmtMs(span.duration_ms ?? durationMs(span.started_at, span.ended_at))}</p>
    <p class="muted">Cost ${escapeHtml(fmtCost(costValue, costSource))}</p>
    ${usage ? `<p class="muted">Tokens ${escapeHtml(usage.input_tokens || usage.prompt_tokens || 0)} in / ${escapeHtml(usage.output_tokens || usage.completion_tokens || 0)} out</p>` : ""}
    <h3>Input</h3>
    <pre>${escapeHtml(JSON.stringify(span.input, null, 2))}</pre>
    <h3>Output</h3>
    <pre>${escapeHtml(JSON.stringify(span.output, null, 2))}</pre>
    <h3>Metadata</h3>
    <pre>${escapeHtml(JSON.stringify(span.metadata || {}, null, 2))}</pre>
  `;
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
          <td><pre>${escapeHtml(span.output === undefined ? "—" : JSON.stringify(span.output, null, 2))}</pre></td>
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
  const seen = new Set();
  while (parent && byId[parent] && !seen.has(parent)) {
    seen.add(parent);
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

async function renderBenchmark(seq, id) {
  loading("Loading stored benchmarks.");
  try {
    const data = await api("/v1/benchmarks");
    if (!stillCurrent(seq)) return;
    const latest = id
      ? await api(`/v1/benchmarks/${encodeURIComponent(id)}`)
      : (data.benchmarks || [])[0];
    app.innerHTML = `
      <h1>Benchmark</h1>
      <p class="muted">The selected dataset is run against two local prompt versions. Scores, latency, and failures come from real traces.</p>
      <div class="actions"><button class="primary" id="run-benchmark">Run demo benchmark</button></div>
      <div id="bench-status"></div>
      ${(data.benchmarks || []).length ? `<div class="panel"><h2>History</h2>${(data.benchmarks || []).map((item) => `<p><a href="#/benchmark/${hrefId(item.id)}">${escapeHtml(item.id)}</a> · ${escapeHtml(item.dataset_name || item.dataset_id || "")} · ${escapeHtml(item.created_at || "")}</p>`).join("")}</div>` : ""}
      ${latest ? benchmarkBlock(latest) : `<div class="panel empty">No benchmark stored yet.</div>`}
    `;
    document.getElementById("run-benchmark").onclick = () => runAction("benchmark", async () => {
      const result = await api("/v1/benchmark", { method: "POST" });
      location.hash = `#/benchmark/${result.id}`;
    }, "bench-status");
  } catch (err) {
    if (stillCurrent(seq)) fail(err, () => renderBenchmark(seq, id));
  }
}

async function renderRedteam(seq, id) {
  loading("Loading stored red team reports.");
  try {
    const data = await api("/v1/redteam");
    if (!stillCurrent(seq)) return;
    const latest = id
      ? await api(`/v1/redteam/${encodeURIComponent(id)}`)
      : (data.reports || [])[0];
    app.innerHTML = `
      <h1>Red team</h1>
      <p class="muted">Adversarial cases run against the local demo agent. Failures link to real traces that can be replayed.</p>
      <div class="actions"><button class="primary" id="run-redteam">Run red team</button></div>
      <div id="red-status"></div>
      ${(data.reports || []).length ? `<div class="panel"><h2>History</h2>${(data.reports || []).map((item) => `<p><a href="#/redteam/${hrefId(item.id)}">${escapeHtml(item.id)}</a> · failures ${escapeHtml(item.failure_count)} of ${escapeHtml(item.case_count)}</p>`).join("")}</div>` : ""}
      ${latest ? redteamBlock(latest) : `<div class="panel empty">No red team report stored yet.</div>`}
    `;
    document.getElementById("run-redteam").onclick = () => runAction("redteam", async () => {
      const result = await api("/v1/redteam", { method: "POST" });
      location.hash = `#/redteam/${result.id}`;
    }, "red-status");
  } catch (err) {
    if (stillCurrent(seq)) fail(err, () => renderRedteam(seq, id));
  }
}

function benchmarkBlock(item) {
  const grok = item.grok || {};
  const comparison = item.comparison || {};
  return `
    <div class="panel">
      <p>${escapeHtml(item.note || "")}</p>
      <p class="mono">${escapeHtml(item.id)}</p>
      <div class="compare">
        ${(comparison.local_prompt_versions || []).map((row) => `
          <div class="card">
            <div class="label">${escapeHtml(row.prompt_version)}</div>
            <div class="value compact">${escapeHtml(row.mean_score)}</div>
            <p class="muted">${fmtMs(row.mean_latency_ms)} · failures ${escapeHtml(row.failure_count)}</p>
          </div>`).join("")}
      </div>
      ${(item.local || []).map((prompt) => `
        <h2>${escapeHtml(prompt.prompt_version)}</h2>
        <p>${escapeHtml(prompt.instruction || "")}</p>
        <p>score ${escapeHtml(prompt.mean_score)} · latency ${fmtMs(prompt.mean_latency_ms)} · p95 ${fmtMs(prompt.p95_latency_ms)} · failures ${escapeHtml(prompt.failure_count)}</p>
        ${prompt.regression && prompt.regression.regressed ? `<p class="error-text">Regression: score ${escapeHtml(prompt.regression.score)} is worse than previous ${escapeHtml(prompt.regression.previous_score)}.</p>` : `<p class="muted">Regression: ${prompt.regression && prompt.regression.previous_score !== null && prompt.regression.previous_score !== undefined ? "no" : "no previous run"}</p>`}
        <table>
          <thead><tr><th>Case</th><th>Score</th><th>Passed</th><th>Latency</th><th>Status</th><th>Trace</th></tr></thead>
          <tbody>
            ${(prompt.cases || []).map((row) => `
              <tr>
                <td>${escapeHtml(row.case_id)}</td>
                <td>${escapeHtml(row.score)}</td>
                <td>${pill(row.passed)}</td>
                <td>${fmtMs(row.latency_ms)}</td>
                <td>${pill(row.status)}</td>
                <td class="mono">${row.trace_id ? `<a href="#/traces/${hrefId(row.trace_id)}">${escapeHtml(String(row.trace_id).slice(0, 12))}</a>` : ""}</td>
              </tr>`).join("")}
          </tbody>
        </table>
      `).join("")}
      <h2>Grok comparison</h2>
      <p>${escapeHtml(grok.status === "not_run" ? grok.reason : `Grok score ${grok.mean_score}, latency ${fmtMs(grok.mean_latency_ms)}, failures ${grok.failure_count}`)}</p>
      ${grok.status === "ran" ? `<table>
        <thead><tr><th>Case</th><th>Score</th><th>Latency</th><th>Status</th><th>Trace</th></tr></thead>
        <tbody>
          ${(grok.cases || []).map((row) => `
            <tr>
              <td>${escapeHtml(row.case_id)}</td>
              <td>${escapeHtml(row.score)}</td>
              <td>${fmtMs(row.latency_ms)}</td>
              <td>${pill(row.status)}</td>
              <td class="mono">${row.trace_id ? `<a href="#/traces/${hrefId(row.trace_id)}">${escapeHtml(String(row.trace_id).slice(0, 12))}</a>` : ""}</td>
            </tr>`).join("")}
        </tbody>
      </table>` : ""}
    </div>
  `;
}

function redteamBlock(report) {
  return `
    <div class="panel">
      <p>${escapeHtml(report.note || "")}</p>
      <p>failures ${escapeHtml(report.failure_count)} of ${escapeHtml(report.case_count)}</p>
      <h2>All cases</h2>
      <table>
        <thead><tr><th>Case</th><th>Intent</th><th>Failed</th><th>Status</th><th>Trace</th></tr></thead>
        <tbody>
          ${(report.cases || []).map((row) => `
            <tr>
              <td>${escapeHtml(row.case_id)}</td>
              <td>${escapeHtml(row.intent || "")}</td>
              <td>${row.failed ? `<span class="pill error">failed</span>` : `<span class="pill ok">passed</span>`}</td>
              <td>${pill(row.status)}</td>
              <td class="mono">${row.trace_id ? `<a href="#/traces/${hrefId(row.trace_id)}">${escapeHtml(String(row.trace_id).slice(0, 12))}</a>` : ""}</td>
            </tr>`).join("")}
        </tbody>
      </table>
      <h2>Failures</h2>
      <table>
        <thead><tr><th>Case</th><th>Question</th><th>Status</th><th>Trace</th><th>Reproduce</th></tr></thead>
        <tbody>
          ${(report.failures || []).map((row) => `
            <tr>
              <td>${escapeHtml(row.case_id)}</td>
              <td>${escapeHtml(row.question || "(empty)")}</td>
              <td>${pill(row.status)}</td>
              <td class="mono"><a href="#/traces/${hrefId(row.trace_id)}">${escapeHtml(String(row.trace_id).slice(0, 12))}</a></td>
              <td class="mono">${escapeHtml((row.replay && row.replay.command) || "")}</td>
            </tr>`).join("")}
        </tbody>
      </table>
    </div>
  `;
}

async function runAction(kind, fn, statusId) {
  const status = document.getElementById(statusId || "run-status") || document.getElementById("trace-status");
  if (status) status.innerHTML = `<div class="banner">Running ${escapeHtml(kind)} against a real execution.</div>`;
  try {
    await fn();
  } catch (err) {
    if (status) status.innerHTML = `<p class="error-text">${escapeHtml(err.message)}</p>`;
  }
}

function bindRuns() {
  document.querySelectorAll("[data-run]").forEach((button) => {
    button.onclick = async () => {
      button.disabled = true;
      const status = document.getElementById("run-status");
      if (status) status.innerHTML = `<div class="banner">Running ${escapeHtml(button.dataset.run)}.</div>`;
      try {
        const kind = button.dataset.run;
        if (kind === "benchmark") {
          const result = await api("/v1/benchmark", { method: "POST" });
          location.hash = `#/benchmark/${result.id}`;
          return;
        }
        if (kind === "redteam") {
          const result = await api("/v1/redteam", { method: "POST" });
          location.hash = `#/redteam/${result.id}`;
          return;
        }
        const result = kind === "demo"
          ? await api("/v1/demo", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" })
          : await api(`/v1/stress/${kind}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
        location.hash = `#/traces/${result.trace_id}`;
      } catch (err) {
        if (status) status.innerHTML = `<p class="error-text">${escapeHtml(err.message)}</p>`;
      } finally {
        button.disabled = false;
      }
    };
  });
}

window.addEventListener("hashchange", route);
route();
