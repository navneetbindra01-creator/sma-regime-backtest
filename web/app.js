/* global Chart */

const form = document.getElementById("config-form");
const runBtn = document.getElementById("run-btn");
const resetBtn = document.getElementById("reset-btn");
const statusEl = document.getElementById("form-status");
const emptyState = document.getElementById("empty-state");
const resultsEl = document.getElementById("results");
const resultsTitle = document.getElementById("results-title");
const resultsMeta = document.getElementById("results-meta");
const kpiStrip = document.getElementById("kpi-strip");
const summaryCards = document.getElementById("summary-cards");
const tickerSelect = document.getElementById("ticker-select");
const tradeCount = document.getElementById("trade-count");
const tradesBody = document.querySelector("#trades-table tbody");
const summaryBody = document.querySelector("#summary-table tbody");

const DEFAULTS = {
  tickers: "XLE",
  start_date: "2026-01-01",
  end_date: "2026-04-01",
  initial_capital_per_position: 10000,
  commission_per_order: 3,
  whole_shares_only: true,
  sma_fast: 20,
  sma_slow: 50,
  max_days_since_cross: 60,
  reentry_band_pct: 2,
  spike_pct: 5,
  auto_spike: true,
  spike_max_events_per_year: 3,
};

let latestPayload = null;
let priceChart = null;
let equityChart = null;

function money(n) {
  return Number(n).toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}

function pct(n) {
  const sign = n > 0 ? "+" : "";
  return `${sign}${Number(n).toFixed(2)}%`;
}

function setStatus(msg, kind = "") {
  statusEl.textContent = msg || "";
  statusEl.className = `status ${kind}`.trim();
}

function numField(name, fallback) {
  const raw = form.elements[name]?.value;
  const n = Number(raw);
  return Number.isFinite(n) ? n : fallback;
}

function formToPayload() {
  return {
    tickers: String(form.elements.tickers?.value || "").trim(),
    start_date: form.elements.start_date?.value || DEFAULTS.start_date,
    end_date: form.elements.end_date?.value || DEFAULTS.end_date,
    initial_capital_per_position: numField(
      "initial_capital_per_position",
      DEFAULTS.initial_capital_per_position
    ),
    commission_per_order: numField("commission_per_order", DEFAULTS.commission_per_order),
    whole_shares_only: Boolean(form.elements.whole_shares_only?.checked),
    sma_fast: numField("sma_fast", DEFAULTS.sma_fast),
    sma_slow: numField("sma_slow", DEFAULTS.sma_slow),
    max_days_since_cross: numField("max_days_since_cross", DEFAULTS.max_days_since_cross),
    reentry_band_pct: numField("reentry_band_pct", DEFAULTS.reentry_band_pct),
    spike_pct: numField("spike_pct", DEFAULTS.spike_pct),
    auto_spike: Boolean(form.elements.auto_spike?.checked),
    spike_max_events_per_year: numField(
      "spike_max_events_per_year",
      DEFAULTS.spike_max_events_per_year
    ),
  };
}

function syncSpikeFields() {
  const auto = Boolean(form.elements.auto_spike?.checked);
  const spikeInput = form.elements.spike_pct;
  const eventsInput = form.elements.spike_max_events_per_year;
  if (spikeInput) {
    spikeInput.disabled = auto;
    spikeInput.title = auto
      ? "Disabled while auto-calculate is on"
      : "Manual spike % above SMA20";
  }
  if (eventsInput) {
    eventsInput.disabled = !auto;
  }
}

function applyDefaults() {
  for (const [key, value] of Object.entries(DEFAULTS)) {
    const el = form.elements[key];
    if (!el) continue;
    if (el.type === "checkbox") el.checked = Boolean(value);
    else el.value = value;
  }
  syncSpikeFields();
  setStatus("");
}

function renderKpis(data) {
  const p = data.portfolio;
  const retClass = p.return_pct >= 0 ? "good" : "bad";
  const chartStats = Object.values(data.charts || {}).map((c) => c.stats || {});
  const canTradeDays = chartStats.reduce((a, s) => a + (s.can_trade_days || 0), 0);
  const regimeDays = chartStats.reduce((a, s) => a + (s.regime_days || 0), 0);
  kpiStrip.innerHTML = `
    <div class="kpi"><span class="label">Initial</span><span class="value">${money(p.initial)}</span></div>
    <div class="kpi"><span class="label">Final</span><span class="value">${money(p.final)}</span></div>
    <div class="kpi"><span class="label">Return</span><span class="value ${retClass}">${pct(p.return_pct)}</span></div>
    <div class="kpi"><span class="label">Orders</span><span class="value">${p.total_orders}</span></div>
    <div class="kpi"><span class="label">Fees</span><span class="value">${money(p.total_commission)}</span></div>
  `;
  kpiStrip.classList.remove("hidden");

  summaryCards.innerHTML = `
    <div class="metric-card"><div class="label">Portfolio initial</div><div class="value">${money(p.initial)}</div></div>
    <div class="metric-card"><div class="label">Portfolio final</div><div class="value">${money(p.final)}</div></div>
    <div class="metric-card"><div class="label">Total return</div><div class="value ${retClass}">${pct(p.return_pct)}</div></div>
    <div class="metric-card"><div class="label">Total orders</div><div class="value">${p.total_orders}</div></div>
    <div class="metric-card"><div class="label">Total fees</div><div class="value">${money(p.total_commission)}</div></div>
    <div class="metric-card"><div class="label">Regime / tradeable days</div><div class="value">${regimeDays} / ${canTradeDays}</div></div>
  `;
}

function renderSummaryTable(rows) {
  summaryBody.innerHTML = rows
    .map((r) => {
      const retClass = r.total_return_pct >= 0 ? "pos" : "neg";
      const spike =
        r.spike_pct != null
          ? `${r.spike_pct}%${r.spike_auto ? " auto" : ""}`
          : "—";
      return `<tr>
        <td>${r.ticker}</td>
        <td>${money(r.initial_capital)}</td>
        <td>${money(r.final_equity)}</td>
        <td class="${retClass}">${pct(r.total_return_pct)}</td>
        <td class="${r.realized_pnl >= 0 ? "pos" : "neg"}">${money(r.realized_pnl)}</td>
        <td class="${r.mtm_pnl >= 0 ? "pos" : "neg"}">${money(r.mtm_pnl)}</td>
        <td>${money(r.total_commission)}</td>
        <td>${r.n_orders}</td>
        <td>${r.n_round_trips}</td>
        <td>${spike}</td>
      </tr>`;
    })
    .join("");
}

function renderTrades(trades) {
  tradeCount.textContent = `${trades.length} fill${trades.length === 1 ? "" : "s"}`;
  tradesBody.innerHTML = trades
    .map((t) => {
      const sideClass = t.side === "BUY" ? "side-buy" : "side-sell";
      const pnlClass = t.realized_pnl >= 0 ? "pos" : "neg";
      return `<tr>
        <td>${t.date}</td>
        <td>${t.ticker}</td>
        <td class="${sideClass}">${t.side}</td>
        <td>${t.reason}</td>
        <td>${money(t.price)}</td>
        <td>${t.quantity}</td>
        <td>${money(t.notional)}</td>
        <td>${money(t.commission)}</td>
        <td class="${pnlClass}">${money(t.realized_pnl)}</td>
        <td>${t.days_since_cross ?? ""}</td>
        <td title="${t.notes || ""}">${t.notes || ""}</td>
      </tr>`;
    })
    .join("");
}

function destroyCharts() {
  if (priceChart) {
    priceChart.destroy();
    priceChart = null;
  }
  if (equityChart) {
    equityChart.destroy();
    equityChart = null;
  }
}

function renderCharts(data, ticker) {
  const chart = data.charts[ticker];
  if (!chart) return;

  const labels = chart.prices.map((p) => p.date);
  const closes = chart.prices.map((p) => p.close);
  const sma20 = chart.prices.map((p) => p.sma20);
  const sma50 = chart.prices.map((p) => p.sma50);

  const buyPoints = chart.trades
    .filter((t) => t.side === "BUY")
    .map((t) => ({ x: t.date, y: t.price }));
  const sellPoints = chart.trades
    .filter((t) => t.side === "SELL")
    .map((t) => ({ x: t.date, y: t.price }));

  // Align scatter points to category labels via null-filled series
  const buySeries = labels.map((d) => {
    const hit = buyPoints.find((p) => p.x === d);
    return hit ? hit.y : null;
  });
  const sellSeries = labels.map((d) => {
    const hit = sellPoints.find((p) => p.x === d);
    return hit ? hit.y : null;
  });

  destroyCharts();

  const gridColor = "rgba(148, 163, 184, 0.12)";
  const tickColor = "#94a3b8";

  priceChart = new Chart(document.getElementById("price-chart"), {
    type: "line",
    data: {
      labels,
      datasets: [
        {
          label: "Close",
          data: closes,
          borderColor: "#e2e8f0",
          backgroundColor: "transparent",
          borderWidth: 1.6,
          pointRadius: 0,
          tension: 0.15,
        },
        {
          label: `SMA${data.config.sma_fast}`,
          data: sma20,
          borderColor: "#5b8cff",
          borderWidth: 1.4,
          pointRadius: 0,
          tension: 0.15,
        },
        {
          label: `SMA${data.config.sma_slow}`,
          data: sma50,
          borderColor: "#a78bfa",
          borderWidth: 1.4,
          pointRadius: 0,
          tension: 0.15,
        },
        {
          label: "Buys",
          data: buySeries,
          type: "scatter",
          showLine: false,
          pointRadius: 5,
          pointBackgroundColor: "#38bdf8",
          pointBorderColor: "#0ea5e9",
        },
        {
          label: "Sells",
          data: sellSeries,
          type: "scatter",
          showLine: false,
          pointRadius: 5,
          pointBackgroundColor: "#fb7185",
          pointBorderColor: "#f43f5e",
        },
      ],
    },
    options: {
      responsive: true,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { labels: { color: tickColor, boxWidth: 12 } },
      },
      scales: {
        x: {
          ticks: { color: tickColor, maxTicksLimit: 8 },
          grid: { color: gridColor },
        },
        y: {
          ticks: { color: tickColor },
          grid: { color: gridColor },
        },
      },
    },
  });

  equityChart = new Chart(document.getElementById("equity-chart"), {
    type: "line",
    data: {
      labels: chart.equity.map((e) => e.date),
      datasets: [
        {
          label: "Equity",
          data: chart.equity.map((e) => e.equity),
          borderColor: "#34d399",
          backgroundColor: "rgba(52, 211, 153, 0.12)",
          fill: true,
          borderWidth: 2,
          pointRadius: 0,
          tension: 0.2,
        },
      ],
    },
    options: {
      responsive: true,
      plugins: {
        legend: { labels: { color: tickColor, boxWidth: 12 } },
      },
      scales: {
        x: {
          ticks: { color: tickColor, maxTicksLimit: 6 },
          grid: { color: gridColor },
        },
        y: {
          ticks: { color: tickColor },
          grid: { color: gridColor },
        },
      },
    },
  });
}

function renderResults(data) {
  latestPayload = data;
  emptyState.classList.add("hidden");
  resultsEl.classList.remove("hidden");

  const cfg = data.config;
  resultsTitle.textContent = cfg.tickers.join(", ");
  const spikeBits = Object.entries(cfg.spike_by_ticker || {})
    .map(([t, v]) => `${t} ${v}%`)
    .join(", ");
  const spikeTxt = cfg.auto_spike
    ? `spike auto ${spikeBits || "—"}`
    : `spike ${cfg.spike_pct != null ? (cfg.spike_pct * 100).toFixed(1) + "%" : "—"}`;
  resultsMeta.textContent = `${cfg.start_date} → ${cfg.end_date} · capital ${money(
    cfg.initial_capital_per_position
  )} / pos · commission ${money(cfg.commission_per_order)} · SMA ${cfg.sma_fast}/${cfg.sma_slow} · ${spikeTxt}`;

  renderKpis(data);
  renderSummaryTable(data.summary);
  renderTrades(data.trades);
  // Fill manual spike field with calibrated value for transparency
  if (cfg.auto_spike && spikeBits) {
    const first = Object.values(cfg.spike_by_ticker || {})[0];
    if (first != null && form.elements.spike_pct) {
      form.elements.spike_pct.value = first;
    }
  }

  tickerSelect.innerHTML = cfg.tickers
    .map((t) => `<option value="${t}">${t}</option>`)
    .join("");
  const first = cfg.tickers[0];
  if (first) renderCharts(data, first);
}

tickerSelect.addEventListener("change", () => {
  if (!latestPayload) return;
  renderCharts(latestPayload, tickerSelect.value);
});

form.addEventListener("submit", async (e) => {
  e.preventDefault();

  // Clear native constraint noise; we validate ourselves with defaults.
  if (!form.checkValidity()) {
    // Common HTML gotcha: min/step can reject defaults like 10000 — report clearly.
    const invalid = form.querySelector(":invalid");
    if (invalid) {
      setStatus(
        `Invalid field "${invalid.name || invalid.id}": ${invalid.validationMessage}`,
        "error"
      );
      invalid.focus();
      return;
    }
  }

  const payload = formToPayload();
  if (!payload.tickers) {
    setStatus("Enter at least one ticker.", "error");
    return;
  }
  if (!(payload.initial_capital_per_position > 0)) {
    setStatus("Capital per position must be greater than 0.", "error");
    return;
  }

  runBtn.disabled = true;
  setStatus("Fetching data and running backtest…");

  try {
    const res = await fetch("/api/backtest", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    let data;
    try {
      data = await res.json();
    } catch {
      throw new Error(`Server returned non-JSON (HTTP ${res.status}). Is the app running?`);
    }
    if (!res.ok || !data.ok) {
      throw new Error(data.error || `Request failed (${res.status})`);
    }
    renderResults(data);
    if (data.portfolio.total_orders === 0) {
      const stats = Object.entries(data.charts || {})
        .map(([t, c]) => {
          const s = c.stats || {};
          return `${t}: ${s.can_trade_days ?? 0} tradeable days / ${s.regime_days ?? 0} regime days`;
        })
        .join("; ");
      setStatus(
        `Backtest complete — no trades. ${stats || "No bullish regime / entry signals in range."}`,
        "ok"
      );
    } else {
      setStatus(
        `Done — ${data.portfolio.total_orders} orders, return ${pct(data.portfolio.return_pct)}.`,
        "ok"
      );
    }
  } catch (err) {
    const msg = err && err.message ? err.message : String(err);
    if (msg === "Failed to fetch" || msg.includes("NetworkError") || msg.includes("fetch")) {
      setStatus(
        "Cannot reach the backtest server. Restart with start-app.ps1 or: python app.py",
        "error"
      );
    } else {
      setStatus(msg, "error");
    }
  } finally {
    runBtn.disabled = false;
  }
});

resetBtn.addEventListener("click", applyDefaults);
form.elements.auto_spike?.addEventListener("change", syncSpikeFields);
applyDefaults();
