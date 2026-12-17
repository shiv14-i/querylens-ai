const queryForm = document.getElementById("query-form");
const questionInput = document.getElementById("question-input");
const questionError = document.getElementById("question-error");
const askBtn = document.getElementById("ask-btn");
const queryProgress = document.getElementById("query-progress");

const sqlForm = document.getElementById("sql-form");
const sqlEditor = document.getElementById("sql-editor");
const csvForm = document.getElementById("csv-form");
const csvFileInput = document.getElementById("csv-file");
const csvStatus = document.getElementById("csv-status");

const modePill = document.getElementById("mode-pill");
const statusRegion = document.getElementById("status-region");
const errorBanner = document.getElementById("error-banner");
const emptyPreview = document.getElementById("empty-preview");
const sampleRunBtn = document.getElementById("sample-run-btn");
const copySqlBtn = document.getElementById("copy-sql-btn");
const resultsSection = document.getElementById("results-section");
const telemetryBadges = document.getElementById("telemetry-badges");
const explanationText = document.getElementById("explanation-text");
const confidenceNote = document.getElementById("confidence-note");
const chartFigure = document.getElementById("chart-figure");
const chartImg = document.getElementById("chart-img");
const chartCaption = document.getElementById("chart-caption");
const statsGrid = document.getElementById("stats-grid");
const resultsTable = document.getElementById("results-table");
const schemaList = document.getElementById("schema-list");
const recentLogsList = document.getElementById("recent-logs");

function announce(message) {
  statusRegion.textContent = message;
}

function showError(message) {
  errorBanner.textContent = `Error: ${message}`;
  errorBanner.hidden = false;
}

function clearError() {
  errorBanner.textContent = "";
  errorBanner.hidden = true;
}

function validateQuestionField() {
  const val = questionInput.value.trim();
  if (val.length < 3) {
    questionInput.setAttribute("aria-invalid", "true");
    questionError.textContent = "Please enter at least 3 characters describing your question.";
    questionError.hidden = false;
    return false;
  }
  questionInput.removeAttribute("aria-invalid");
  questionError.textContent = "";
  questionError.hidden = true;
  return true;
}

questionInput.addEventListener("input", () => {
  if (questionInput.getAttribute("aria-invalid") === "true" && questionInput.value.trim().length >= 3) {
    validateQuestionField();
  }
});

questionInput.addEventListener("blur", () => {
  if (questionInput.value.trim().length > 0) {
    validateQuestionField();
  }
});

questionInput.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    queryForm.requestSubmit();
  }
});

document.querySelectorAll(".chip[data-prompt]").forEach((btn) => {
  btn.addEventListener("click", () => {
    questionInput.value = btn.getAttribute("data-prompt") || "";
    validateQuestionField();
    queryForm.requestSubmit();
  });
});

if (sampleRunBtn) {
  sampleRunBtn.addEventListener("click", () => {
    questionInput.value = "Show revenue and units sold by product category";
    validateQuestionField();
    queryForm.requestSubmit();
  });
}

if (copySqlBtn) {
  copySqlBtn.addEventListener("click", async () => {
    const sqlText = sqlEditor.value.trim();
    if (!sqlText || !navigator.clipboard) return;
    try {
      await navigator.clipboard.writeText(sqlText);
      const original = copySqlBtn.textContent;
      copySqlBtn.textContent = "Copied!";
      announce("SQL copied to clipboard.");
      setTimeout(() => {
        copySqlBtn.textContent = original;
      }, 1500);
    } catch {
      announce("Could not copy SQL.");
    }
  });
}

async function refreshHealthAndSidebar() {
  try {
    const [healthRes, schemaRes, metricsRes] = await Promise.all([
      fetch("/health"),
      fetch("/api/schema"),
      fetch("/api/metrics"),
    ]);

    if (healthRes.ok) {
      const health = await healthRes.json();
      if (health.mode === "gemini") {
        modePill.textContent = `● Live Gemini (${health.model})`;
        modePill.className = "pill pill-live";
      } else {
        modePill.textContent = "◆ Demo Mode (Ready to Test)";
        modePill.className = "pill pill-demo";
      }
    }

    if (schemaRes.ok) {
      const schemaData = await schemaRes.json();
      renderSchema(schemaData.tables || []);
    }

    if (metricsRes.ok) {
      const metrics = await metricsRes.json();
      document.getElementById("m-queries").textContent = String(metrics.total_queries ?? 0);
      document.getElementById("m-rate").textContent = `${metrics.success_rate ?? 0}%`;
      document.getElementById("m-tokens").textContent = String(metrics.total_tokens ?? 0);
      document.getElementById("m-latency").textContent = `${metrics.avg_latency_ms ?? 0} ms`;
      renderRecentLogs(metrics.recent_logs || []);
    }
  } catch {
    modePill.textContent = "Offline";
  }
}

function renderRecentLogs(logs) {
  if (!recentLogsList) return;
  recentLogsList.replaceChildren();
  if (!logs.length) {
    const li = document.createElement("li");
    li.className = "hint";
    li.textContent = "No queries logged yet. Run a prompt above to start tracking.";
    recentLogsList.append(li);
    return;
  }

  logs.slice(0, 5).forEach((entry) => {
    const li = document.createElement("li");
    li.className = "log-item";

    const header = document.createElement("div");
    header.className = "log-item-header";

    const statusBadge = document.createElement("span");
    statusBadge.textContent = entry.status === "success" ? "✓ Success" : "✕ Error";

    const meta = document.createElement("span");
    meta.className = "hint";
    meta.textContent = `${entry.total_tokens ?? 0} tok · ${entry.latency_ms ?? 0} ms`;

    header.append(statusBadge, meta);

    const qText = document.createElement("p");
    qText.className = "log-question";
    qText.textContent = entry.question || "[SQL]";

    li.append(header, qText);
    recentLogsList.append(li);
  });
}

function renderSchema(tables) {
  schemaList.replaceChildren();
  tables.forEach((tbl) => {
    const card = document.createElement("div");
    card.className = "schema-item";

    const header = document.createElement("div");
    header.className = "schema-item-header";
    const nameEl = document.createElement("span");
    nameEl.textContent = tbl.table;
    const countEl = document.createElement("span");
    countEl.className = "hint";
    countEl.textContent = `${tbl.row_count} rows`;
    header.append(nameEl, countEl);

    const colsEl = document.createElement("p");
    colsEl.className = "schema-cols";
    colsEl.textContent = tbl.columns.map((c) => c.name).join(", ");

    card.append(header, colsEl);
    schemaList.append(card);
  });
}

function renderQueryPayload(data, isManualSql = false) {
  if (emptyPreview) emptyPreview.hidden = true;
  resultsSection.hidden = false;
  sqlEditor.value = data.sql || "";
  explanationText.textContent = isManualSql
    ? "Executed custom read-only SQL query."
    : data.explanation || "";
  confidenceNote.textContent = isManualSql ? "" : data.confidence_note || "";

  telemetryBadges.replaceChildren();
  const t = data.telemetry || {};
  const badges = [
    `${data.mode || "manual"}`,
    `${t.total_tokens ?? 0} tokens`,
    `${t.latency_ms ?? 0} ms`,
    `$${t.estimated_cost_usd ?? 0}`,
  ];
  badges.forEach((text) => {
    const span = document.createElement("span");
    span.className = "pill";
    span.textContent = text;
    telemetryBadges.append(span);
  });

  const analytics = data.analytics || {};
  if (analytics.chart && analytics.chart.data_uri) {
    chartImg.src = analytics.chart.data_uri;
    chartImg.alt = analytics.chart.caption || "Query results chart";
    chartCaption.textContent = analytics.chart.caption || "";
    chartFigure.hidden = false;
  } else {
    chartFigure.hidden = true;
    chartImg.removeAttribute("src");
  }

  renderStats(analytics.numeric_summary || {});
  renderTable(data.columns || [], data.rows || []);
}

function renderStats(numericSummary) {
  statsGrid.replaceChildren();
  const entries = Object.entries(numericSummary);
  entries.forEach(([col, stats]) => {
    const card = document.createElement("div");
    card.className = "stat-card";

    const title = document.createElement("h3");
    title.textContent = col;

    const line1 = document.createElement("p");
    line1.textContent = `Sum: ${stats.sum ?? "-"} · Mean: ${stats.mean ?? "-"}`;

    const line2 = document.createElement("p");
    line2.textContent = `Min: ${stats.min ?? "-"} · Max: ${stats.max ?? "-"}`;

    card.append(title, line1, line2);
    statsGrid.append(card);
  });
}

function renderTable(columns, rows) {
  const thead = resultsTable.querySelector("thead");
  const tbody = resultsTable.querySelector("tbody");
  const caption = document.getElementById("results-table-caption");

  thead.replaceChildren();
  tbody.replaceChildren();
  caption.textContent = `Showing ${rows.length} row(s) across ${columns.length} column(s)`;

  if (!columns.length) {
    return;
  }

  const headRow = document.createElement("tr");
  columns.forEach((col) => {
    const th = document.createElement("th");
    th.scope = "col";
    th.textContent = col;
    headRow.append(th);
  });
  thead.append(headRow);

  if (!rows.length) {
    const emptyRow = document.createElement("tr");
    const td = document.createElement("td");
    td.colSpan = columns.length;
    td.textContent = "No matching rows returned.";
    emptyRow.append(td);
    tbody.append(emptyRow);
    return;
  }

  rows.forEach((row) => {
    const tr = document.createElement("tr");
    columns.forEach((col) => {
      const td = document.createElement("td");
      td.setAttribute("data-label", col);
      const val = row[col];
      td.textContent = val === null || val === undefined ? "—" : String(val);
      tr.append(td);
    });
    tbody.append(tr);
  });
}

queryForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  clearError();

  if (!validateQuestionField()) {
    questionInput.focus();
    return;
  }

  askBtn.disabled = true;
  queryProgress.hidden = false;

  try {
    const res = await fetch("/api/query", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question: questionInput.value.trim() }),
    });
    const body = await res.json();
    if (!res.ok) {
      throw new Error(body.detail || "Failed to process query.");
    }
    renderQueryPayload(body, false);
    announce(`Query completed with ${body.rows.length} rows.`);
    await refreshHealthAndSidebar();
  } catch (err) {
    showError(err.message || "Unexpected error.");
    announce("Query failed.");
  } finally {
    askBtn.disabled = false;
    queryProgress.hidden = true;
  }
});

sqlForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  clearError();
  const sql = sqlEditor.value.trim();
  if (!sql) return;

  const submitBtn = sqlForm.querySelector('button[type="submit"]');
  if (submitBtn) submitBtn.disabled = true;

  try {
    const res = await fetch("/api/execute-sql", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ sql }),
    });
    const body = await res.json();
    if (!res.ok) {
      throw new Error(body.detail || "SQL execution failed.");
    }
    renderQueryPayload(body, true);
    announce(`Executed custom SQL with ${body.rows.length} rows.`);
    await refreshHealthAndSidebar();
  } catch (err) {
    showError(err.message || "SQL execution failed.");
  } finally {
    if (submitBtn) submitBtn.disabled = false;
  }
});

csvForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  clearError();
  const file = csvFileInput.files && csvFileInput.files[0];
  if (!file) {
    csvStatus.textContent = "Choose a .csv file first.";
    return;
  }

  const submitBtn = csvForm.querySelector('button[type="submit"]');
  if (submitBtn) submitBtn.disabled = true;

  const formData = new FormData();
  formData.append("file", file);
  csvStatus.textContent = "Importing CSV…";

  try {
    const res = await fetch("/api/upload-csv", {
      method: "POST",
      body: formData,
    });
    const body = await res.json();
    if (!res.ok) {
      throw new Error(body.detail || "CSV upload failed.");
    }
    csvStatus.textContent = body.message;
    announce(body.message);
    await refreshHealthAndSidebar();
  } catch (err) {
    csvStatus.textContent = err.message;
    showError(err.message);
  } finally {
    if (submitBtn) submitBtn.disabled = false;
  }
});

refreshHealthAndSidebar();
