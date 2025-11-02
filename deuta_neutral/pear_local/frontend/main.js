const API_BASE = "http://127.0.0.1:8000/api";
const STORAGE_KEY = "pear-local-settings";

const METRIC_CONFIG = [
  {
    key: "pearson_corr",
    label: "Pearson Corr",
    tooltip: "Linear correlation of the closing prices (1h candles).",
    format: (v) => formatNumber(v, 3),
  },
  {
    key: "cointegration_pvalue",
    label: "EG p-value",
    tooltip: "Engle-Granger cointegration test p-value (lower is stronger).",
    format: (v) => formatNumber(v, 4),
  },
  {
    key: "beta_last",
    label: "Beta (last)",
    tooltip: "Latest hedge ratio between leg A and B.",
    format: (v) => formatNumber(v, 3),
  },
  {
    key: "spread_last",
    label: "Spread (last)",
    tooltip: "Most recent spread level using the selected beta.",
    format: (v) => formatNumber(v, 2),
  },
  {
    key: "zscore_now",
    label: "Z-score (now)",
    tooltip: "Current z-score of the spread.",
    format: (v) => formatNumber(v, 2),
  },
  {
    key: "spread_volatility",
    label: "Spread Vol",
    tooltip: "Std. deviation of log spread returns.",
    format: (v) => formatNumber(v, 4),
  },
  {
    key: "half_life_hours",
    label: "Half-life (h)",
    tooltip: "Ornstein-Uhlenbeck half-life estimate in hours.",
    format: (v) => formatNumber(v, 1),
  },
];

const state = {
  pairs: [],
  params: null,
  metrics: null,
  backtest: null,
};

const elements = {
  pairSelect: document.getElementById("pair-select"),
  lookback: document.getElementById("lookback-input"),
  zEnter: document.getElementById("z-enter-input"),
  zExit: document.getElementById("z-exit-input"),
  betaMethod: document.getElementById("beta-method-select"),
  fees: document.getElementById("fees-input"),
  slippage: document.getElementById("slippage-input"),
  holding: document.getElementById("holding-input"),
  stopz: document.getElementById("stopz-input"),
  updateBtn: document.getElementById("update-button"),
  refreshBtn: document.getElementById("refresh-button"),
  metricsGrid: document.getElementById("metrics-grid"),
  status: document.getElementById("status-message"),
  kpiTableBody: document.querySelector("#kpi-table tbody"),
  downloadEquity: document.getElementById("download-equity"),
  downloadTrades: document.getElementById("download-trades"),
  downloadMetrics: document.getElementById("download-metrics"),
  toast: document.getElementById("toast"),
};

async function init() {
  renderMetricSkeletons();
  applySavedSettings();
  bindEvents();
  await loadPairs();
  if (state.params) {
    await updateDashboard();
  }
}

function bindEvents() {
  elements.updateBtn.addEventListener("click", () => updateDashboard());
  elements.refreshBtn.addEventListener("click", () => refreshData());

  const inputs = [
    elements.lookback,
    elements.zEnter,
    elements.zExit,
    elements.betaMethod,
    elements.fees,
    elements.slippage,
    elements.holding,
    elements.stopz,
    elements.pairSelect,
  ];

  inputs.forEach((input) => {
    input.addEventListener("change", () => {
      persistSettings();
    });
  });

  elements.downloadEquity.addEventListener("click", () => {
    if (!state.backtest) return;
    const rows = [["timestamp", "equity"]];
    state.backtest.equity_curve.forEach((pt) => rows.push([pt.timestamp, pt.equity]));
    downloadCsv("equity_curve.csv", rows);
  });

  elements.downloadTrades.addEventListener("click", () => {
    if (!state.backtest) return;
    const header = [
      "direction",
      "entry_time",
      "exit_time",
      "entry_z",
      "exit_z",
      "beta",
      "pnl",
      "pnl_pct",
      "duration_hours",
    ];
    const rows = [header];
    state.backtest.trades.forEach((trade) => {
      rows.push(header.map((key) => trade[key]));
    });
    downloadCsv("trades.csv", rows);
  });

  elements.downloadMetrics.addEventListener("click", () => {
    if (!state.metrics || !state.backtest) return;
    const payload = {
      metrics: state.metrics,
      backtest: {
        stats: state.backtest.stats,
        params: state.backtest.params,
      },
    };
    downloadJson("metrics.json", payload);
  });
}

async function loadPairs() {
  try {
    const data = await fetchJson(`${API_BASE}/pairs`);
    state.pairs = data.pairs || [];
    populatePairSelect();
    restoreSelectedPair();
  } catch (error) {
    showStatus(`Failed to load pairs: ${error.message}`, "error");
    throw error;
  }
}

function populatePairSelect() {
  elements.pairSelect.innerHTML = "";
  state.pairs.forEach((pair, index) => {
    const option = document.createElement("option");
    option.value = index.toString();
    option.textContent = `${pair.A} / ${pair.B}`;
    elements.pairSelect.appendChild(option);
  });
}

function renderMetricSkeletons() {
  elements.metricsGrid.innerHTML = "";
  METRIC_CONFIG.forEach((metric) => {
    const card = document.createElement("div");
    card.className = "metric-card";
    card.innerHTML = `
      <div class="label">
        ${metric.label}
        <span class="tooltip" data-tooltip="${metric.tooltip}">?</span>
      </div>
      <div class="value" data-metric="${metric.key}">--</div>
    `;
    elements.metricsGrid.appendChild(card);
  });
}

function applySavedSettings() {
  const settings = loadSettings();
  if (!settings) {
    state.params = getCurrentParams();
    return;
  }

  if (typeof settings.pairIndex === "number") {
    elements.pairSelect.value = settings.pairIndex.toString();
  }
  elements.lookback.value = settings.lookback ?? elements.lookback.value;
  elements.zEnter.value = settings.z_enter ?? elements.zEnter.value;
  elements.zExit.value = settings.z_exit ?? elements.zExit.value;
  elements.betaMethod.value = settings.beta_method ?? elements.betaMethod.value;
  elements.fees.value = settings.fees_bps ?? elements.fees.value;
  elements.slippage.value = settings.slippage_bps ?? elements.slippage.value;
  elements.holding.value = settings.max_holding_hours ?? elements.holding.value;
  elements.stopz.value = settings.stop_z ?? "";

  state.params = getCurrentParams();
}

function restoreSelectedPair() {
  const settings = loadSettings();
  if (!settings || typeof settings.pairIndex !== "number") return;
  if (settings.pairIndex >= 0 && settings.pairIndex < state.pairs.length) {
    elements.pairSelect.value = settings.pairIndex.toString();
  }
}

function loadSettings() {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

function persistSettings() {
  const params = getCurrentParams();
  const payload = {
    pairIndex: params.pairIndex,
    lookback: params.lookback,
    z_enter: params.z_enter,
    z_exit: params.z_exit,
    beta_method: params.beta_method,
    fees_bps: params.fees_bps,
    slippage_bps: params.slippage_bps,
    max_holding_hours: params.max_holding_hours,
    stop_z: params.stop_z,
  };
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(payload));
  } catch {
    /* ignore storage quota issues */
  }
  state.params = params;
}

function getCurrentParams() {
  const pairIndex = Number(elements.pairSelect.value) || 0;
  const pair = state.pairs[pairIndex] || state.pairs[0];
  return {
    pairIndex,
    A: pair ? pair.A : "BTCUSDT",
    B: pair ? pair.B : "ETHUSDT",
    lookback: clamp(Number(elements.lookback.value), 50, 1000),
    z_enter: Number(elements.zEnter.value),
    z_exit: Number(elements.zExit.value),
    beta_method: elements.betaMethod.value,
    fees_bps: Number(elements.fees.value),
    slippage_bps: Number(elements.slippage.value),
    max_holding_hours: Number(elements.holding.value),
    stop_z: elements.stopz.value !== "" ? Number(elements.stopz.value) : null,
  };
}

async function updateDashboard() {
  persistSettings();
  const params = state.params;
  if (!params) return;

  setLoading(true);
  showStatus("Loading metrics…", "info");

  try {
    const metricsData = await fetchMetrics(params);
    state.metrics = metricsData;
    renderMetrics(metricsData);

    showStatus("Running backtest…", "info");
    const backtestData = await fetchBacktest(params);
    state.backtest = backtestData;
    renderCharts(backtestData, params);
    renderKpiTable(backtestData.stats);

    showStatus("Dashboard updated.", "success");
    showToast("Dashboard updated.", "success");
  } catch (error) {
    console.error(error);
    showStatus(`Update failed: ${error.message}`, "error");
    showToast(error.message, "error");
  } finally {
    setLoading(false);
  }
}

async function refreshData() {
  setLoading(true);
  showStatus("Refreshing local cache…", "info");
  try {
    const response = await postJson(`${API_BASE}/refresh`, { force: true });
    const symbols = response.symbols ? response.symbols.join(", ") : "";
    showStatus(`Refresh complete for: ${symbols}`, "success");
    showToast("Cache refresh complete.", "success");
  } catch (error) {
    showStatus(`Refresh failed: ${error.message}`, "error");
    showToast(error.message, "error");
  } finally {
    setLoading(false);
  }
}

function renderMetrics(metricsData) {
  METRIC_CONFIG.forEach((metric) => {
    const el = elements.metricsGrid.querySelector(`[data-metric="${metric.key}"]`);
    if (!el) return;
    const value = metricsData[metric.key];
    el.textContent = metric.format(value);
  });
}

function renderCharts(backtest, params) {
  renderSpreadChart(backtest, params);
  renderZscoreChart(backtest, params);
}

function renderSpreadChart(backtest, params) {
  const spreadSeries = backtest.spread_series || [];
  const meanSeries = backtest.spread_mean_series || [];
  const trades = backtest.trades || [];
  const spreadMap = new Map(spreadSeries.map((pt) => [pt.timestamp, pt.value]));

  if (!spreadSeries.length) {
    Plotly.react("spread-chart", [], {
      paper_bgcolor: "rgba(0,0,0,0)",
      plot_bgcolor: "rgba(0,0,0,0)",
      annotations: [
        {
          text: "No spread data available.",
          showarrow: false,
          font: { color: "#93a4c1" },
        },
      ],
    });
    return;
  }

  const x = spreadSeries.map((pt) => pt.timestamp);
  const y = spreadSeries.map((pt) => pt.value);
  const meanY = meanSeries.map((pt) => pt.value);

  const spreadTrace = {
    x,
    y,
    type: "scatter",
    mode: "lines",
    name: "Spread",
    line: { color: "#4f9cf9", width: 2 },
  };

  const meanTrace = {
    x: meanSeries.map((pt) => pt.timestamp),
    y: meanY,
    type: "scatter",
    mode: "lines",
    name: `Rolling Mean (${params.lookback})`,
    line: { color: "#9fa6ff", width: 2, dash: "dot" },
  };

  const longEntries = { x: [], y: [], type: "scatter", mode: "markers", name: "Long Entry", marker: { symbol: "triangle-up", size: 12, color: "#2ecc71" } };
  const shortEntries = { x: [], y: [], type: "scatter", mode: "markers", name: "Short Entry", marker: { symbol: "triangle-down", size: 12, color: "#e76f51" } };
  const exits = { x: [], y: [], type: "scatter", mode: "markers", name: "Exit", marker: { symbol: "diamond", size: 10, color: "#f4a261" } };

  trades.forEach((trade) => {
    const entryValue = spreadMap.get(trade.entry_time) ?? null;
    const exitValue = spreadMap.get(trade.exit_time) ?? null;
    if (trade.direction === "long") {
      longEntries.x.push(trade.entry_time);
      longEntries.y.push(entryValue);
    } else {
      shortEntries.x.push(trade.entry_time);
      shortEntries.y.push(entryValue);
    }
    exits.x.push(trade.exit_time);
    exits.y.push(exitValue);
  });

  const traces = [spreadTrace, meanTrace];
  if (longEntries.x.length) traces.push(longEntries);
  if (shortEntries.x.length) traces.push(shortEntries);
  if (exits.x.length) traces.push(exits);

  const shapes = trades.map((trade) => ({
    type: "rect",
    xref: "x",
    yref: "paper",
    x0: trade.entry_time,
    x1: trade.exit_time,
    y0: 0,
    y1: 1,
    fillcolor: trade.direction === "long" ? "rgba(46, 204, 113, 0.08)" : "rgba(231, 111, 81, 0.08)",
    line: { width: 0 },
  }));

  const layout = {
    margin: { l: 50, r: 20, t: 30, b: 40 },
    paper_bgcolor: "rgba(0,0,0,0)",
    plot_bgcolor: "rgba(0,0,0,0)",
    legend: { orientation: "h", y: -0.2, x: 0 },
    xaxis: { color: "#93a4c1", type: "date" },
    yaxis: { color: "#93a4c1", tickformat: ".2f" },
    shapes,
  };

  Plotly.react("spread-chart", traces, layout, { displayModeBar: false, responsive: true });
}

function renderZscoreChart(backtest, params) {
  const zSeries = backtest.zscore_series || [];
  const trades = backtest.trades || [];
  const x = zSeries.map((pt) => pt.timestamp);
  const y = zSeries.map((pt) => pt.value);

  if (!zSeries.length) {
    Plotly.react("zscore-chart", [], {
      paper_bgcolor: "rgba(0,0,0,0)",
      plot_bgcolor: "rgba(0,0,0,0)",
      annotations: [
        {
          text: "No z-score data available.",
          showarrow: false,
          font: { color: "#93a4c1" },
        },
      ],
    });
    return;
  }

  const trace = {
    x,
    y,
    type: "scatter",
    mode: "lines",
    name: "Z-score",
    line: { color: "#50fa7b", width: 2 },
  };

  const shapes = [
    horizontalLine(params.z_enter, "#e67e22"),
    horizontalLine(-params.z_enter, "#e67e22"),
    horizontalLine(params.z_exit, "#9fa6ff"),
  ];
  if (params.z_exit !== 0) {
    shapes.push(horizontalLine(-params.z_exit, "#9fa6ff"));
  }
  if (params.stop_z !== null && !Number.isNaN(params.stop_z)) {
    shapes.push(horizontalLine(params.stop_z, "#e76f51", "dash"));
    shapes.push(horizontalLine(-params.stop_z, "#e76f51", "dash"));
  }

  const layout = {
    margin: { l: 50, r: 20, t: 30, b: 40 },
    paper_bgcolor: "rgba(0,0,0,0)",
    plot_bgcolor: "rgba(0,0,0,0)",
    legend: { orientation: "h", y: -0.2, x: 0 },
    xaxis: { color: "#93a4c1", type: "date" },
    yaxis: { color: "#93a4c1", tickformat: ".2f" },
    shapes,
  };

  Plotly.react("zscore-chart", [trace], layout, { displayModeBar: false, responsive: true });
}

function horizontalLine(value, color, dash = "dot") {
  return {
    type: "line",
    xref: "paper",
    x0: 0,
    x1: 1,
    y0: value,
    y1: value,
    line: { color, dash, width: 1.5 },
  };
}

function renderKpiTable(stats) {
  if (!stats) return;
  const rows = `
    <tr>
      <td>${formatPercent(stats.total_return)}</td>
      <td>${formatPercent(stats.cagr)}</td>
      <td>${formatPercent(stats.max_drawdown, 2)}</td>
      <td>${formatNumber(stats.sharpe, 2)}</td>
      <td>${stats.trades ?? "--"}</td>
      <td>${formatPercent(stats.win_rate)}</td>
      <td>${formatCurrency(stats.avg_trade)}</td>
      <td>${formatCurrency(stats.median_trade)}</td>
      <td>${formatNumber(stats.profit_factor, 2)}</td>
      <td>${formatPercent(stats.exposure_time_pct / 100)}</td>
    </tr>
  `;
  elements.kpiTableBody.innerHTML = rows;
}

async function fetchMetrics(params) {
  const query = new URLSearchParams({
    A: params.A,
    B: params.B,
    lookback: params.lookback,
    beta_method: params.beta_method,
  });
  return fetchJson(`${API_BASE}/metrics?${query.toString()}`);
}

async function fetchBacktest(params) {
  const query = new URLSearchParams({
    A: params.A,
    B: params.B,
    lookback: params.lookback,
    beta_method: params.beta_method,
    capital: 10000,
    z_enter: params.z_enter,
    z_exit: params.z_exit,
    fees_bps: params.fees_bps,
    slippage_bps: params.slippage_bps,
    max_holding_hours: params.max_holding_hours,
  });
  if (params.stop_z !== null) {
    query.set("stop_z", params.stop_z);
  }
  return fetchJson(`${API_BASE}/backtest?${query.toString()}`);
}

async function fetchJson(url) {
  const response = await fetch(url);
  if (!response.ok) {
    const text = await response.text();
    throw new Error(text || response.statusText);
  }
  return response.json();
}

async function postJson(url, payload) {
  const response = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    const text = await response.text();
    throw new Error(text || response.statusText);
  }
  return response.json();
}

function setLoading(isLoading) {
  elements.updateBtn.disabled = isLoading;
  elements.refreshBtn.disabled = isLoading;
  if (isLoading) {
    elements.updateBtn.textContent = "Working…";
  } else {
    elements.updateBtn.textContent = "Update Charts";
  }
}

function showStatus(message, level = "info") {
  elements.status.textContent = message;
  elements.status.className = `status-message ${level === "success" ? "success" : level === "error" ? "error" : ""}`;
}

function showToast(message, variant = "info") {
  if (!elements.toast) return;
  elements.toast.textContent = message;
  elements.toast.className = `toast ${variant}`;
  elements.toast.classList.remove("hidden");
  setTimeout(() => elements.toast.classList.add("hidden"), 3500);
}

function formatNumber(value, decimals = 2) {
  if (value === null || value === undefined) return "--";
  const num = Number(value);
  if (!Number.isFinite(num)) return num === Infinity ? "∞" : num === -Infinity ? "-∞" : "--";
  if (Number.isNaN(num)) return "--";
  return num.toFixed(decimals);
}

function formatPercent(value, decimals = 2) {
  if (value === null || value === undefined) return "--";
  const num = Number(value);
  if (!Number.isFinite(num) || Number.isNaN(num)) return "--";
  return `${(num * 100).toFixed(decimals)}%`;
}

function formatCurrency(value) {
  if (value === null || value === undefined) return "--";
  const num = Number(value);
  if (!Number.isFinite(num) || Number.isNaN(num)) return "--";
  return `$${num.toFixed(2)}`;
}

function downloadCsv(filename, rows) {
  const csvContent = rows
    .map((row) =>
      row
        .map((cell) => {
          const value = cell === null || cell === undefined ? "" : cell;
          if (typeof value === "string" && value.includes(",")) {
            return `"${value.replace(/"/g, '""')}"`;
          }
          return value;
        })
        .join(",")
    )
    .join("\n");
  downloadBlob(filename, csvContent, "text/csv");
}

function downloadJson(filename, data) {
  const content = JSON.stringify(data, null, 2);
  downloadBlob(filename, content, "application/json");
}

function downloadBlob(filename, content, mime) {
  const blob = new Blob([content], { type: mime });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  setTimeout(() => {
    URL.revokeObjectURL(link.href);
    link.remove();
  }, 0);
}

function clamp(value, min, max) {
  if (Number.isNaN(value)) return min;
  return Math.max(min, Math.min(value, max));
}

init();
