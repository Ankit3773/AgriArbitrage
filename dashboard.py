"""
AgriArbitrage Enhanced Dashboard v2.0  +  AI Chat Assistant
=============================================================
Run: python dashboard.py
Opens at: http://localhost:8000

Features:
- Dark / light theme toggle
- Interactive Chart.js charts
- Crop & mandi filters
- Auto-refresh every 60 seconds (chat panel is preserved)
- More graphs (price trends, mandi comparison)
- Responsive mobile layout
- Profit calculator
- AI Chat Assistant (Gemini -> Groq -> offline via POST /api/chat; GET /api/health)
"""
import csv
import json
import logging
import mimetypes
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, parse_qs, urlparse

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

BASE_DIR    = Path(__file__).resolve().parent
RESULTS_DIR = BASE_DIR / "results"
DATA_DIR    = BASE_DIR / "data"

# ── Lazy-load chat engine (safe if groq not installed yet) ───────────────────
try:
    from chat_engine import run_chat
    CHAT_ENABLED = True
except ImportError as _ce:
    logging.warning(f"chat_engine import failed: {_ce}")
    CHAT_ENABLED = False
    def run_chat(message, history, client_ip="", lang=None):
        return {"reply": "Chat engine not available. Check chat_engine.py and dependencies.", "tools_used": []}


def read_csv(name, folder=None):
    folder = folder or RESULTS_DIR
    path   = folder / name
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def page_html():
    return r"""<!DOCTYPE html>
<html lang="en" data-theme="light">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>AgriArbitrage AI Dashboard</title>
  <script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.0/dist/chart.umd.min.js"></script>
  <style>
    :root {
      --bg: #f0f4f1; --surface: #fff; --border: #d4e0d8;
      --text: #1a2e22; --muted: #6b8070; --green: #1b6b3a;
      --green2: #2e7d32; --accent: #e65100; --header-bg: linear-gradient(135deg,#1a3d26,#2e7d32);
      --card-shadow: 0 2px 12px rgba(0,0,0,.08); --badge-green: #2e7d32; --badge-text: white;
    }
    [data-theme="dark"] {
      --bg: #0d1f14; --surface: #152010; --border: #2a4030;
      --text: #c8e6c9; --muted: #81c784; --green: #66bb6a;
      --green2: #4caf50; --accent: #ff8a65; --header-bg: linear-gradient(135deg,#0a1a0e,#1b5e20);
      --card-shadow: 0 2px 12px rgba(0,0,0,.4); --badge-green: #4caf50; --badge-text: #0d1f14;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; transition: background .2s, color .2s; }
    body { font-family: 'Segoe UI', Arial, sans-serif; background: var(--bg); color: var(--text); }

    header {
      background: var(--header-bg); color: white;
      padding: 20px 5%; display: flex; justify-content: space-between; align-items: center;
      position: sticky; top: 0; z-index: 100; box-shadow: 0 2px 8px rgba(0,0,0,.3);
    }
    header h1 { font-size: 26px; font-weight: 700; }
    header p { opacity: .8; font-size: 13px; margin-top: 3px; }
    .header-right { display: flex; align-items: center; gap: 12px; }
    .refresh-badge { font-size: 11px; opacity: .7; color: white; }
    .theme-btn {
      background: rgba(255,255,255,.15); border: 1px solid rgba(255,255,255,.3);
      color: white; padding: 6px 14px; border-radius: 20px; cursor: pointer; font-size: 13px;
    }
    .theme-btn:hover { background: rgba(255,255,255,.25); }

    main { max-width: 1400px; margin: auto; padding: 20px; }

    /* KPI Cards */
    .kpi-grid { display: grid; grid-template-columns: repeat(5, 1fr); gap: 12px; margin-bottom: 20px; }
    .kpi { background: var(--surface); border: 1px solid var(--border); border-radius: 14px;
           padding: 16px; box-shadow: var(--card-shadow); }
    .kpi label { color: var(--muted); font-size: 12px; font-weight: 600; text-transform: uppercase; letter-spacing: .5px; }
    .kpi value { display: block; font-size: 26px; font-weight: 700; color: var(--green2); margin-top: 4px; }
    .kpi sub { font-size: 12px; color: var(--muted); }

    /* Filters */
    .filters { background: var(--surface); border: 1px solid var(--border); border-radius: 12px;
               padding: 14px 18px; margin-bottom: 18px; display: flex; gap: 16px; flex-wrap: wrap; align-items: center; }
    .filters label { font-size: 13px; color: var(--muted); font-weight: 600; }
    .filters select { background: var(--bg); color: var(--text); border: 1px solid var(--border);
                      border-radius: 8px; padding: 6px 10px; font-size: 13px; cursor: pointer; }

    /* Sections */
    section { background: var(--surface); border: 1px solid var(--border); border-radius: 14px;
              margin-bottom: 20px; padding: 20px; box-shadow: var(--card-shadow); }
    section h2 { font-size: 18px; font-weight: 700; color: var(--text); margin-bottom: 16px;
                 padding-bottom: 10px; border-bottom: 2px solid var(--border); }

    /* Charts grid */
    .charts-2col { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
    .charts-3col { display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px; }
    .chart-card { border: 1px solid var(--border); border-radius: 10px; padding: 14px; background: var(--surface); }
    .chart-card h3 { font-size: 13px; color: var(--muted); margin-bottom: 10px; font-weight: 600; }
    .chart-card canvas { max-height: 240px; }

    /* Static graphs */
    .graph-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px; }
    .graph-box { border: 1px solid var(--border); border-radius: 10px; overflow: hidden; }
    .graph-box img { width: 100%; height: 220px; object-fit: contain; background: var(--surface); cursor: zoom-in; }
    .graph-box a { display: block; text-align: center; padding: 8px; font-size: 12px;
                   color: var(--green); font-weight: 600; text-decoration: none; }

    /* Tables */
    .table-wrap { overflow: auto; max-height: 480px; }
    table { border-collapse: collapse; width: 100%; font-size: 13px; }
    th { background: var(--bg); color: var(--muted); text-align: left; position: sticky; top: 0; font-size: 11px; text-transform: uppercase; letter-spacing: .4px; }
    th, td { border-bottom: 1px solid var(--border); padding: 9px 10px; }
    tr:hover td { background: var(--bg); }
    .badge { color: white; background: var(--badge-green); border-radius: 20px; padding: 3px 10px; font-size: 11px; font-weight: 700; }
    .badge-red { background: #c62828; }

    /* Tabs */
    .tabs { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 14px; }
    .tab-btn { border: 1px solid var(--border); background: var(--bg); color: var(--muted);
               border-radius: 20px; padding: 6px 14px; cursor: pointer; font-size: 13px; }
    .tab-btn.active { background: var(--green2); border-color: var(--green2); color: white; font-weight: 600; }

    /* Progress */
    pre { background: #0d2616; color: #a5d6a7; padding: 16px; border-radius: 10px;
          white-space: pre-wrap; font-size: 12px; line-height: 1.6; }

    /* Downloads */
    .downloads { display: flex; gap: 10px; flex-wrap: wrap; }
    .dl-link { text-decoration: none; border: 1px solid var(--border); border-radius: 8px;
               padding: 8px 14px; color: var(--green); font-size: 13px; background: var(--bg); }
    .dl-link:hover { background: var(--green2); color: white; border-color: var(--green2); }

    /* Profit Calculator */
    .calc-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 20px; }
    .form-group { display: flex; flex-direction: column; gap: 6px; }
    .form-group label { font-size: 12px; color: var(--muted); font-weight: 600; text-transform: uppercase; }
    .form-group input, .form-group select { background: var(--bg); color: var(--text); border: 1px solid var(--border);
                                            border-radius: 8px; padding: 8px 12px; font-size: 14px; }
    .calc-btn { background: var(--green2); color: white; border: none; padding: 10px 24px;
                border-radius: 8px; cursor: pointer; font-size: 14px; font-weight: 600; }
    .calc-result { margin-top: 14px; padding: 14px; background: var(--bg); border-radius: 10px;
                   border: 1px solid var(--border); font-size: 15px; font-weight: 600; }

    /* Status & Demo Notice Strip */
    .status-strip { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px;
                    background: var(--surface); border: 1px solid var(--border); border-radius: 12px;
                    padding: 10px 16px; margin-bottom: 14px; font-size: 13px; }
    .demo-banner { background: #fff8e1; color: #795548; border: 1px solid #ffe082; border-radius: 10px;
                   padding: 10px 16px; margin-bottom: 16px; font-size: 13px; display: flex; justify-content: space-between; align-items: center; }
    [data-theme="dark"] .demo-banner { background: #2c2410; color: #ffe082; border-color: #6d4c00; }
    .module-nav { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 16px; }
    .module-pill { text-decoration: none; font-size: 12px; font-weight: 600; color: var(--green);
                   background: var(--surface); border: 1px solid var(--border); border-radius: 20px; padding: 6px 13px; }
    .module-pill:hover { background: var(--green2); color: white; border-color: var(--green2); }
    .mod-split { display: grid; grid-template-columns: 1.2fr 1fr; gap: 16px; align-items: start; }
    .mod-img-box { border: 1px solid var(--border); border-radius: 10px; overflow: hidden; background: var(--surface); }
    .mod-img-box img { width: 100%; height: auto; max-height: 320px; object-fit: contain; display: block; }
    .mod-img-box a { display: block; text-align: center; padding: 6px; font-size: 12px; color: var(--green); text-decoration: none; font-weight: 600; }
    @media (max-width: 900px) { .mod-split { grid-template-columns: 1fr; } }

    @media (max-width: 900px) {
      .kpi-grid { grid-template-columns: repeat(2, 1fr); }
      .charts-2col, .charts-3col, .graph-grid { grid-template-columns: 1fr; }
      .calc-grid { grid-template-columns: 1fr; }
    }
  </style>
</head>
<body>
  <header>
    <div>
      <h1>🌾 AgriArbitrage AI Dashboard</h1>
      <p>Real Indian mandi price forecasting & profit optimization | v2.0</p>
    </div>
    <div class="header-right">
      <span class="refresh-badge" id="refresh-timer">Auto-refresh in 60s</span>
      <button class="theme-btn" onclick="toggleTheme()">🌙 Dark Mode</button>
    </div>
  </header>

  <main>
    <!-- Data Source & Last Updated Strip -->
    <div class="status-strip">
      <div>
        <strong>Data source:</strong> <span id="data-source-badge">Loading...</span>
        <span style="margin:0 10px;color:var(--border);">|</span>
        <strong>Last updated:</strong> <span id="last-updated-text">–</span>
      </div>
      <div style="color:var(--muted);">
        Records: <strong id="kpi-rows">–</strong>
      </div>
    </div>

    <!-- Demo Data Notice (automatically hidden when data_source === 'real') -->
    <div class="demo-banner" id="demo-notice" style="display:none;">
      <span>⚠️ <strong>Demo data notice:</strong> Running on calibrated synthetic fallback data (add <code>DATA_GOV_API_KEY</code> in <code>.env</code> and run <code>python main.py --refresh</code> for live Agmarknet prices).</span>
    </div>

    <!-- KPI Cards -->
    <div class="kpi-grid">
      <div class="kpi"><label>Tuned Model RMSE</label><value id="kpi-rmse">–</value><sub>Rs/quintal</sub></div>
      <div class="kpi"><label>MAPE</label><value id="kpi-mape">–</value><sub>mean abs % error</sub></div>
      <div class="kpi"><label>Average Profit / qtl</label><value id="kpi-profit">–</value><sub>Rs per quintal</sub></div>
      <div class="kpi"><label>Mandi Pick Accuracy</label><value id="kpi-accuracy">–</value><sub>vs oracle</sub></div>
      <div class="kpi"><label>Series Analyzed</label><value id="kpi-pairs">–</value><sub>crop-mandi pairs</sub></div>
    </div>

    <!-- 6-Module Navigation -->
    <nav class="module-nav">
      <a class="module-pill" href="#sec-prediction">1. Crop Price Prediction</a>
      <a class="module-pill" href="#sec-comparison">2. Multi-Mandi Comparison</a>
      <a class="module-pill" href="#sec-recommendation">3. Best Mandi Recommendation</a>
      <a class="module-pill" href="#sec-best-time">4. Best Time to Sell</a>
      <a class="module-pill" href="#sec-profit">5. Net Profit Calculation</a>
      <a class="module-pill" href="#sec-weather">6. Weather Integration</a>
    </nav>

    <!-- Filters -->
    <div class="filters">
      <label>🌾 Crop:</label>
      <select id="filter-crop" onchange="applyFilters()">
        <option value="ALL">All Crops</option>
      </select>
      <label>🏪 Mandi:</label>
      <select id="filter-mandi" onchange="applyFilters()">
        <option value="ALL">All Mandis</option>
      </select>
      <label>📊 Stage:</label>
      <select id="filter-stage" onchange="applyFilters()">
        <option value="tuned">Tuned</option>
        <option value="default">Default</option>
        <option value="baseline">Baseline</option>
        <option value="ALL">All Stages</option>
      </select>
    </div>

    <!-- Module 1: Crop Price Prediction -->
    <section id="sec-prediction">
      <h2>1. Crop Price Prediction</h2>
      <div class="charts-2col" style="margin-bottom:16px;">
        <div class="chart-card"><h3>RMSE by Model &amp; Stage</h3><canvas id="chart-rmse"></canvas></div>
        <div class="chart-card"><h3>R² Score by Model</h3><canvas id="chart-r2"></canvas></div>
      </div>
      <div class="mod-split">
        <div id="table-prediction" class="table-wrap"></div>
        <div class="mod-img-box">
          <a href="/results/graph_actual_vs_predicted.png" target="_blank">
            <img src="/results/graph_actual_vs_predicted.png" alt="Actual vs Predicted" onerror="this.style.display='none'">
          </a>
          <a href="/results/graph_actual_vs_predicted.png" target="_blank">Actual vs Predicted (1, 3, 7 Days Horizon)</a>
        </div>
      </div>
    </section>

    <!-- Module 2: Multi-Mandi Comparison -->
    <section id="sec-comparison">
      <h2>2. Multi-Mandi Comparison</h2>
      <div class="mod-split">
        <div id="table-comparison" class="table-wrap"></div>
        <div class="mod-img-box">
          <a href="/results/graph_multi_mandi_comparison.png" target="_blank">
            <img src="/results/graph_multi_mandi_comparison.png" alt="Multi-Mandi Comparison" onerror="this.style.display='none'">
          </a>
          <a href="/results/graph_multi_mandi_comparison.png" target="_blank">Current vs Forecast Across Buy &amp; Sell Mandis</a>
        </div>
      </div>
    </section>

    <!-- Module 3: Best Mandi Recommendation -->
    <section id="sec-recommendation">
      <h2>3. Best Mandi Recommendation</h2>
      <div class="charts-2col" style="margin-bottom:16px;">
        <div class="chart-card"><h3>Avg Profit by Crop &amp; Strategy</h3><canvas id="chart-profit"></canvas></div>
        <div class="chart-card"><h3>Pick Accuracy by Crop (%)</h3><canvas id="chart-accuracy"></canvas></div>
      </div>
      <div id="recommendations" class="table-wrap"></div>
    </section>

    <!-- Module 4: Best Time to Sell -->
    <section id="sec-best-time">
      <h2>4. Best Time to Sell</h2>
      <div class="mod-split">
        <div id="table-best-time" class="table-wrap"></div>
        <div class="mod-img-box">
          <a href="/results/graph_best_time_to_sell.png" target="_blank">
            <img src="/results/graph_best_time_to_sell.png" alt="Best Time to Sell" onerror="this.style.display='none'">
          </a>
          <a href="/results/graph_best_time_to_sell.png" target="_blank">7-Day Expected Net Profit Timing Curve</a>
        </div>
      </div>
    </section>

    <!-- Module 5: Net Profit Calculation -->
    <section id="sec-profit">
      <h2>5. Net Profit Calculation</h2>
      <div class="calc-grid" style="margin-bottom:18px;">
        <div>
          <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;">
            <div class="form-group">
              <label>Crop</label>
              <select id="calc-crop">
                <option>Potato</option><option>Onion</option><option>Tomato</option><option>Wheat</option>
              </select>
            </div>
            <div class="form-group">
              <label>Buy Price (Rs/qtl)</label>
              <input type="number" id="calc-buy" value="1800" min="0">
            </div>
            <div class="form-group">
              <label>Sell Price (Rs/qtl)</label>
              <input type="number" id="calc-sell" value="2200" min="0">
            </div>
            <div class="form-group">
              <label>Distance (km)</label>
              <input type="number" id="calc-distance" value="450" min="0">
            </div>
            <div class="form-group">
              <label>Extra Hold Days</label>
              <input type="number" id="calc-days" value="1" min="0">
            </div>
            <div class="form-group" style="justify-content:flex-end;padding-top:20px;">
              <button class="calc-btn" onclick="calculateProfit()">Calculate Profit</button>
            </div>
          </div>
        </div>
        <div class="calc-result" id="calc-output">
          Enter values and click Calculate to see profit breakdown.
        </div>
      </div>
      <div class="mod-split">
        <div id="table-profit-breakdown" class="table-wrap"></div>
        <div class="mod-img-box">
          <a href="/results/graph_arbitrage_profit.png" target="_blank">
            <img src="/results/graph_arbitrage_profit.png" alt="Net Profit Calculation" onerror="this.style.display='none'">
          </a>
          <a href="/results/graph_arbitrage_profit.png" target="_blank">Net Profit Across Top Routes</a>
        </div>
      </div>
    </section>

    <!-- Module 6: Weather Integration -->
    <section id="sec-weather">
      <h2>6. Weather Integration</h2>
      <p style="font-size:13px;color:var(--muted);margin-bottom:12px;">
        Historical &amp; 7-day forecast temperature, rainfall, and humidity sourced from <strong>Open-Meteo API</strong> and merged into price forecasting features.
      </p>
      <div class="mod-split">
        <div id="table-weather" class="table-wrap"></div>
        <div class="mod-img-box">
          <a href="/results/graph_weather_importance.png" target="_blank">
            <img src="/results/graph_weather_importance.png" alt="Weather Feature Importance" onerror="this.style.display='none'">
          </a>
          <a href="/results/graph_weather_importance.png" target="_blank">Weather Feature Importance in ML Models</a>
        </div>
      </div>
    </section>

    <!-- Static Graphs -->
    <section>
      <h2>📈 Generated Charts</h2>
      <div class="graph-grid" id="graph-grid"></div>
    </section>

    <!-- Result Tables -->
    <section>
      <h2>📋 Result Tables</h2>
      <div class="tabs">
        <button class="tab-btn active" data-table="table_model_comparison.csv">Model Comparison</button>
        <button class="tab-btn" data-table="table_model_comparison_by_horizon.csv">By Horizon (1/3/7d)</button>
        <button class="tab-btn" data-table="table_multi_mandi_comparison.csv">Multi-Mandi Comparison</button>
        <button class="tab-btn" data-table="arbitrage_recommendation_latest.csv">Recommendations</button>
        <button class="tab-btn" data-table="table_best_time_to_sell.csv">Best Time to Sell</button>
        <button class="tab-btn" data-table="table_profit_breakdown.csv">Profit Breakdown</button>
        <button class="tab-btn" data-table="table_weather_summary.csv">Weather Summary</button>
        <button class="tab-btn" data-table="table_arbitrage_backtest.csv">Arbitrage Backtest</button>
        <button class="tab-btn" data-table="table_parameters.csv">Best Parameters</button>
        <button class="tab-btn" data-table="model_results_all.csv">All Results</button>
      </div>
      <div id="datatable" class="table-wrap"></div>
    </section>

    <!-- Progress Summary -->
    <section>
      <h2>📝 Progress Summary</h2>
      <pre id="summary">Loading...</pre>
    </section>

    <!-- Downloads -->
    <section>
      <h2>⬇️ Downloads</h2>
      <div class="downloads" id="downloads"></div>
    </section>
  </main>

  <script>
  // ── Theme ───────────────────────────────────────────────────────────────────
  function toggleTheme() {
    const html = document.documentElement;
    const isDark = html.getAttribute('data-theme') === 'dark';
    html.setAttribute('data-theme', isDark ? 'light' : 'dark');
    document.querySelector('.theme-btn').textContent = isDark ? '🌙 Dark Mode' : '☀️ Light Mode';
  }

  // ── Helpers ─────────────────────────────────────────────────────────────────
  function esc(v) {
    return String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  }
  function renderTable(rows) {
    if (!rows.length) return '<p style="color:var(--muted);padding:12px;">No data available.</p>';
    const cols = Object.keys(rows[0]);
    let h = '<table><thead><tr>' + cols.map(c => `<th>${esc(c)}</th>`).join('') + '</tr></thead><tbody>';
    for (const row of rows) {
      h += '<tr>' + cols.map(c => {
        const v = row[c] ?? '';
        if (c === 'recommended' && String(v).toLowerCase() === 'true')
          return '<td><span class="badge">✓ Best</span></td>';
        const num = parseFloat(v);
        if (!isNaN(num) && (c.includes('profit') || c === 'net_profit_per_qtl')) {
          const cls = num >= 0 ? '' : ' badge-red';
          return `<td><span class="badge${cls}">${num >= 0 ? '+' : ''}${num.toFixed(1)}</span></td>`;
        }
        return `<td>${esc(v)}</td>`;
      }).join('') + '</tr>';
    }
    return h + '</tbody></table>';
  }

  // ── Charts ──────────────────────────────────────────────────────────────────
  const charts = {};
  function destroyChart(id) { if (charts[id]) { charts[id].destroy(); delete charts[id]; } }

  const COLORS = ['#2e7d32','#1565c0','#e65100','#6a1b9a','#00838f','#f57f17','#ad1457','#4e342e'];

  function buildRmseChart(rows) {
    destroyChart('rmse');
    const stage = document.getElementById('filter-stage').value;
    const filtered = rows.filter(r => stage === 'ALL' || r.stage === stage);
    const models = [...new Set(filtered.map(r => r.model))];
    const stages = [...new Set(filtered.map(r => r.stage))].filter(s => stage === 'ALL' ? true : s === stage);
    const ctx = document.getElementById('chart-rmse').getContext('2d');
    charts['rmse'] = new Chart(ctx, {
      type: 'bar',
      data: {
        labels: models,
        datasets: stages.map((s, i) => ({
          label: s,
          data: models.map(m => {
            const r = filtered.find(x => x.model === m && x.stage === s);
            return r ? parseFloat(r.RMSE) : null;
          }),
          backgroundColor: COLORS[i] + 'cc',
          borderColor: COLORS[i],
          borderWidth: 1,
        }))
      },
      options: {
        responsive: true, maintainAspectRatio: true,
        plugins: { legend: { labels: { color: 'var(--text)' } } },
        scales: {
          x: { ticks: { color: 'var(--muted)' }, grid: { color: 'var(--border)' } },
          y: { ticks: { color: 'var(--muted)' }, grid: { color: 'var(--border)' },
               title: { display: true, text: 'RMSE (Rs/qtl)', color: 'var(--muted)' } }
        }
      }
    });
  }

  function buildR2Chart(rows) {
    destroyChart('r2');
    const stage = document.getElementById('filter-stage').value;
    const filtered = rows.filter(r => stage === 'ALL' ? r.stage === 'tuned' : r.stage === stage);
    const models = [...new Set(filtered.map(r => r.model))];
    const ctx = document.getElementById('chart-r2').getContext('2d');
    charts['r2'] = new Chart(ctx, {
      type: 'bar',
      data: {
        labels: models,
        datasets: [{
          label: 'R² Score',
          data: models.map(m => { const r = filtered.find(x => x.model === m); return r ? parseFloat(r.R2) : null; }),
          backgroundColor: models.map((_, i) => COLORS[i % COLORS.length] + 'cc'),
          borderColor: models.map((_, i) => COLORS[i % COLORS.length]),
          borderWidth: 1,
        }]
      },
      options: {
        responsive: true, maintainAspectRatio: true,
        plugins: { legend: { display: false } },
        scales: {
          x: { ticks: { color: 'var(--muted)' }, grid: { color: 'var(--border)' } },
          y: { min: 0, max: 1, ticks: { color: 'var(--muted)' }, grid: { color: 'var(--border)' },
               title: { display: true, text: 'R² Score', color: 'var(--muted)' } }
        }
      }
    });
  }

  function buildProfitChart(rows) {
    destroyChart('profit');
    destroyChart('accuracy');
    const crops = rows.map(r => r.crop || r['']);
    const ctx1 = document.getElementById('chart-profit').getContext('2d');
    charts['profit'] = new Chart(ctx1, {
      type: 'bar',
      data: {
        labels: crops,
        datasets: [
          { label: 'AI Strategy', data: rows.map(r => parseFloat(r.profit_ai)), backgroundColor: '#2e7d32cc', borderColor: '#2e7d32', borderWidth: 1 },
          { label: 'Always Delhi', data: rows.map(r => parseFloat(r.profit_always_delhi)), backgroundColor: '#1565c0cc', borderColor: '#1565c0', borderWidth: 1 },
          { label: 'Oracle', data: rows.map(r => parseFloat(r.profit_oracle)), backgroundColor: '#6a1b9acc', borderColor: '#6a1b9a', borderWidth: 1 },
        ]
      },
      options: {
        responsive: true, maintainAspectRatio: true,
        plugins: { legend: { labels: { color: 'var(--text)' } } },
        scales: {
          x: { ticks: { color: 'var(--muted)' }, grid: { color: 'var(--border)' } },
          y: { ticks: { color: 'var(--muted)' }, grid: { color: 'var(--border)' },
               title: { display: true, text: 'Avg Profit (Rs/qtl)', color: 'var(--muted)' } }
        }
      }
    });
    const ctx2 = document.getElementById('chart-accuracy').getContext('2d');
    charts['accuracy'] = new Chart(ctx2, {
      type: 'doughnut',
      data: {
        labels: crops,
        datasets: [{ data: rows.map(r => parseFloat(r['pick_accuracy_%'] || 0)), backgroundColor: COLORS }]
      },
      options: {
        responsive: true, maintainAspectRatio: true,
        plugins: {
          legend: { labels: { color: 'var(--text)' } },
          tooltip: { callbacks: { label: ctx => `${ctx.label}: ${ctx.raw}%` } }
        }
      }
    });
  }

  // ── Graphs grid ─────────────────────────────────────────────────────────────
  const GRAPH_FILES = [
    ['graph_actual_vs_predicted.png',    '1. Actual vs Predicted Prices'],
    ['graph_tuning_before_after.png',    '1. Tuning: Before vs After'],
    ['graph_multi_mandi_comparison.png', '2. Multi-Mandi Comparison'],
    ['graph_best_time_to_sell.png',      '4. Best Time to Sell'],
    ['graph_arbitrage_profit.png',       '5. Net Profit Calculation'],
    ['graph_weather_importance.png',     '6. Weather Feature Importance'],
    ['graph_price_trends.png',           'Price Trends by Crop'],
    ['graph_mandi_comparison.png',       'Price Distribution by Mandi'],
  ];
  function buildGraphGrid() {
    const grid = document.getElementById('graph-grid');
    grid.innerHTML = GRAPH_FILES.map(([file, title]) =>
      `<div class="graph-box">
        <a href="/results/${file}" target="_blank"><img src="/results/${file}" alt="${title}" onerror="this.closest('.graph-box').style.display='none'"></a>
        <a href="/results/${file}" target="_blank">${title}</a>
      </div>`
    ).join('');
  }

  // ── Profit Calculator (Module 5 formula) ────────────────────────────────────
  const CROP_PARAMS = {
    'Potato': {shrink: 0.005, store: 2.5},
    'Onion':  {shrink: 0.010, store: 3.5},
    'Tomato': {shrink: 0.025, store: 7.0},
    'Wheat':  {shrink: 0.002, store: 1.5},
  };
  function calculateProfit() {
    const crop = document.getElementById('calc-crop').value;
    const buy  = parseFloat(document.getElementById('calc-buy').value) || 0;
    const sell = parseFloat(document.getElementById('calc-sell').value) || 0;
    const dist = parseFloat(document.getElementById('calc-distance').value) || 0;
    const days = Math.max(0, parseFloat(document.getElementById('calc-days').value) || 0);
    const p = CROP_PARAMS[crop] || {shrink: 0.005, store: 2.5};
    const freight   = dist * 0.22;
    const mandiFee  = sell * 0.02;
    const loading   = 15.0;
    const shrinkage = sell * p.shrink;
    const holding   = p.store * days;
    const profit    = (sell - buy) - freight - mandiFee - loading - shrinkage - holding;
    const color = profit >= 0 ? '#2e7d32' : '#c62828';
    document.getElementById('calc-output').innerHTML = `
      <div style="margin-bottom:10px;font-size:18px;color:${color};">
        Net Profit: <strong>${profit >= 0 ? '+' : ''}Rs ${profit.toFixed(1)}/qtl</strong>
      </div>
      <table style="font-size:13px;width:100%;">
        <tr><td>Sell - Buy</td><td><b>+Rs ${(sell-buy).toFixed(1)}</b></td></tr>
        <tr><td>Freight (${dist} km × Rs 0.22)</td><td style="color:#c62828;">-Rs ${freight.toFixed(1)}</td></tr>
        <tr><td>Mandi Fee (2%)</td><td style="color:#c62828;">-Rs ${mandiFee.toFixed(1)}</td></tr>
        <tr><td>Loading / Unloading</td><td style="color:#c62828;">-Rs ${loading.toFixed(1)}</td></tr>
        <tr><td>Shrinkage (${(p.shrink*100).toFixed(1)}%)</td><td style="color:#c62828;">-Rs ${shrinkage.toFixed(1)}</td></tr>
        <tr><td>Holding (${days} days × Rs ${p.store})</td><td style="color:#c62828;">-Rs ${holding.toFixed(1)}</td></tr>
      </table>`;
  }

  // ── Filters & State ─────────────────────────────────────────────────────────
  let allModelRows = [], allComparisonRows = [], allRecRows = [], allBestTimeRows = [], allProfitRows = [];

  function filterRowsBySelection(rows, cropCol='crop', mandiCols=['mandi','buy_at','sell_at','best_sell_mandi']) {
    const fc = document.getElementById('filter-crop').value;
    const fm = document.getElementById('filter-mandi').value;
    return rows.filter(r => {
      if (fc !== 'ALL' && (r[cropCol] || '') !== fc) return false;
      if (fm !== 'ALL') {
        const hasMandi = mandiCols.some(col => (r[col] || '') === fm);
        if (!hasMandi) return false;
      }
      return true;
    });
  }

  function populateFilters(comparisonRows, backtestRows) {
    const cropSel  = document.getElementById('filter-crop');
    const mandiSel = document.getElementById('filter-mandi');
    if (cropSel.options.length <= 1) {
      const crops = [...new Set([...comparisonRows.map(r => r.crop), ...backtestRows.map(r => r.crop || r[''])].filter(c => c && c !== 'ALL'))];
      crops.forEach(c => { const o = document.createElement('option'); o.value = c; o.textContent = c; cropSel.appendChild(o); });
    }
    if (mandiSel.options.length <= 1) {
      const mandis = [...new Set(comparisonRows.map(r => r.mandi).filter(Boolean))];
      mandis.forEach(m => { const o = document.createElement('option'); o.value = m; o.textContent = m; mandiSel.appendChild(o); });
    }
  }

  function applyFilters() {
    buildRmseChart(allModelRows);
    buildR2Chart(allModelRows);
    document.getElementById('table-comparison').innerHTML = renderTable(filterRowsBySelection(allComparisonRows, 'crop', ['mandi']));
    document.getElementById('recommendations').innerHTML = renderTable(filterRowsBySelection(allRecRows, 'crop', ['buy_at','sell_at']));
    document.getElementById('table-best-time').innerHTML = renderTable(filterRowsBySelection(allBestTimeRows, 'crop', ['buy_at','best_sell_mandi']));
    document.getElementById('table-profit-breakdown').innerHTML = renderTable(filterRowsBySelection(allProfitRows, 'crop', ['buy_at','sell_at']));
  }

  // ── Load all data ───────────────────────────────────────────────────────────
  async function loadAll() {
    // Summary & Status Banner
    fetch('/api/summary').then(r => r.json()).then(d => {
      document.getElementById('summary').textContent   = d.text || 'Run main.py first.';
      document.getElementById('kpi-rmse').textContent  = (d.best_rmse && d.best_rmse !== '–') ? d.best_rmse : '–';

      const mape = (d.best_mape ?? '').toString().trim().replace(/%+$/, '');
      document.getElementById('kpi-mape').textContent = (mape && mape !== '–' && mape.toLowerCase() !== 'nan')
        ? mape + '%' : '–';

      const prof = (d.avg_profit ?? '').toString().trim();
      document.getElementById('kpi-profit').textContent = (prof && prof !== '–' && prof.toLowerCase() !== 'nan')
        ? (prof.startsWith('Rs') ? prof : 'Rs ' + prof) : '–';

      const acc = (d.pick_accuracy ?? '').toString().trim().replace(/%+$/, '');
      document.getElementById('kpi-accuracy').textContent = (acc && acc !== '–' && acc.toLowerCase() !== 'nan')
        ? acc + '%' : '–';

      document.getElementById('kpi-pairs').textContent = d.pairs || '–';
      document.getElementById('kpi-rows').textContent  = d.total_rows || '–';

      const badge = document.getElementById('data-source-badge');
      const notice = document.getElementById('demo-notice');
      const isReal = (d.data_source || '').toLowerCase() === 'real';
      if (badge) {
        badge.textContent = isReal ? '🟢 Real Data (data.gov.in Agmarknet)' : '🟡 Synthetic Fallback Data';
        badge.style.color = isReal ? '#2e7d32' : '#e65100';
        badge.style.fontWeight = '700';
      }
      if (notice) {
        notice.style.display = isReal ? 'none' : 'flex';
      }
      const lu = document.getElementById('last-updated-text');
      if (lu) lu.textContent = d.last_updated || '–';
    });

    // Module 1: Model comparison
    const modelRows = await fetch('/api/csv/table_model_comparison.csv').then(r => r.json());
    allModelRows = modelRows;
    buildRmseChart(modelRows);
    buildR2Chart(modelRows);
    document.getElementById('table-prediction').innerHTML = renderTable(modelRows);
    document.getElementById('datatable').innerHTML = renderTable(modelRows);

    // Module 2: Multi-Mandi Comparison
    const compRows = await fetch('/api/csv/table_multi_mandi_comparison.csv').then(r => r.json());
    allComparisonRows = compRows;
    document.getElementById('table-comparison').innerHTML = renderTable(compRows);

    // Module 3: Backtest & Recommendations
    const backtestRows = await fetch('/api/csv/table_arbitrage_backtest.csv').then(r => r.json());
    buildProfitChart(backtestRows.filter(r => (r.crop || r['']) !== 'ALL'));
    populateFilters(compRows, backtestRows);

    const recRows = await fetch('/api/csv/arbitrage_recommendation_latest.csv').then(r => r.json());
    allRecRows = recRows;
    document.getElementById('recommendations').innerHTML = renderTable(recRows);

    // Module 4: Best Time to Sell
    fetch('/api/csv/table_best_time_to_sell.csv').then(r => r.json()).then(rows => {
      allBestTimeRows = rows;
      document.getElementById('table-best-time').innerHTML = renderTable(rows);
    });

    // Module 5: Net Profit Breakdown
    fetch('/api/csv/table_profit_breakdown.csv').then(r => r.json()).then(rows => {
      allProfitRows = rows;
      document.getElementById('table-profit-breakdown').innerHTML = renderTable(rows);
    });

    // Module 6: Weather Summary
    fetch('/api/csv/table_weather_summary.csv').then(r => r.json()).then(rows => {
      document.getElementById('table-weather').innerHTML = renderTable(rows);
    });

    // Downloads
    fetch('/api/files').then(r => r.json()).then(files => {
      document.getElementById('downloads').innerHTML = files.map(f =>
        `<a class="dl-link" href="/results/${encodeURIComponent(f)}" download>${f}</a>`
      ).join('');
    });

    buildGraphGrid();
  }

  // Tab buttons
  document.querySelectorAll('.tab-btn[data-table]').forEach(btn => {
    btn.onclick = () => {
      document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      fetch('/api/csv/' + encodeURIComponent(btn.dataset.table)).then(r => r.json()).then(rows => {
        document.getElementById('datatable').innerHTML = renderTable(rows);
      });
    };
  });

  loadAll();
  </script>

  <!-- ═══════════════════════════════════════════════════════════════════════
       AGRIBOT CHAT ASSISTANT
       ════════════════════════════════════════════════════════════════════ -->
  <style>
    /* ── Floating button ───────────────────────────────────────────────────── */
    #chat-fab {
      position: fixed; bottom: 28px; right: 28px; z-index: 9000;
      width: 58px; height: 58px; border-radius: 50%;
      background: var(--green2); color: white; font-size: 26px;
      border: none; cursor: pointer; box-shadow: 0 4px 18px rgba(0,0,0,.35);
      display: flex; align-items: center; justify-content: center;
      transition: transform .15s, box-shadow .15s;
    }
    #chat-fab:hover { transform: scale(1.1); box-shadow: 0 6px 24px rgba(0,0,0,.4); }
    #chat-fab .badge {
      position: absolute; top: -4px; right: -4px; width: 18px; height: 18px;
      background: #e53935; border-radius: 50%; font-size: 10px;
      display: none; align-items: center; justify-content: center;
    }

    /* ── Panel ─────────────────────────────────────────────────────────────── */
    #chat-panel {
      position: fixed; bottom: 100px; right: 28px; z-index: 9000;
      width: 370px; max-width: calc(100vw - 40px);
      background: var(--surface); border: 1px solid var(--border);
      border-radius: 18px; box-shadow: 0 8px 32px rgba(0,0,0,.22);
      display: none; flex-direction: column; overflow: hidden;
      font-family: 'Segoe UI', Arial, sans-serif;
    }
    #chat-panel.open { display: flex; }

    /* Header */
    #chat-header {
      background: var(--header-bg); color: white;
      padding: 14px 16px; display: flex; justify-content: space-between; align-items: center;
    }
    #chat-header .title { font-weight: 700; font-size: 15px; }
    #chat-header .subtitle { font-size: 11px; opacity: .75; margin-top: 2px; }
    #chat-close {
      background: rgba(255,255,255,.18); border: none; color: white;
      border-radius: 8px; padding: 4px 10px; cursor: pointer; font-size: 15px;
    }
    #chat-header .head-actions { display: flex; gap: 6px; align-items: center; }
    #chat-lang {
      background: rgba(255,255,255,.18); color: white; border: 1px solid rgba(255,255,255,.35);
      border-radius: 8px; padding: 4px 6px; font-size: 13px; cursor: pointer; font-family: inherit;
    }
    #chat-lang option { color: #222; }

    /* Suggestions */
    #chat-suggestions {
      padding: 10px 12px 0; display: flex; flex-wrap: wrap; gap: 6px;
    }
    .suggestion-btn {
      background: var(--bg); border: 1px solid var(--border); color: var(--green);
      border-radius: 20px; padding: 5px 11px; font-size: 12px; cursor: pointer;
      white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 100%;
    }
    .suggestion-btn:hover { background: var(--green2); color: white; border-color: var(--green2); }

    /* Messages */
    #chat-messages {
      flex: 1; overflow-y: auto; padding: 12px; display: flex;
      flex-direction: column; gap: 10px; max-height: 320px; min-height: 180px;
    }
    .msg { max-width: 86%; display: flex; flex-direction: column; gap: 2px; }
    .msg.user { align-self: flex-end; align-items: flex-end; }
    .msg.assistant { align-self: flex-start; align-items: flex-start; }
    .bubble {
      padding: 10px 13px; border-radius: 14px; font-size: 13.5px;
      line-height: 1.55; word-break: break-word;
    }
    .msg.user    .bubble { background: var(--green2); color: white; border-bottom-right-radius: 4px; }
    .msg.assistant .bubble {
      background: var(--bg); color: var(--text);
      border: 1px solid var(--border); border-bottom-left-radius: 4px;
    }
    .tools-line {
      font-size: 11px; color: var(--muted); padding: 0 4px;
    }

    /* Typing indicator */
    .typing-bubble { display: flex; gap: 4px; align-items: center; padding: 10px 14px; }
    .typing-dot {
      width: 7px; height: 7px; background: var(--muted); border-radius: 50%;
      animation: bounce 1.1s infinite;
    }
    .typing-dot:nth-child(2) { animation-delay: .18s; }
    .typing-dot:nth-child(3) { animation-delay: .36s; }
    @keyframes bounce { 0%,80%,100% { transform: translateY(0); } 40% { transform: translateY(-7px); } }

    /* Input area */
    #chat-input-row {
      display: flex; gap: 8px; padding: 10px 12px;
      border-top: 1px solid var(--border); background: var(--surface);
    }
    #chat-input {
      flex: 1; border: 1px solid var(--border); border-radius: 10px;
      padding: 8px 12px; font-size: 13px; resize: none; background: var(--bg);
      color: var(--text); font-family: inherit; outline: none;
      max-height: 90px; overflow-y: auto;
    }
    #chat-input:focus { border-color: var(--green2); }
    #chat-send {
      background: var(--green2); color: white; border: none;
      border-radius: 10px; padding: 0 14px; font-size: 18px;
      cursor: pointer; flex-shrink: 0;
    }
    #chat-send:hover { background: var(--green); }
    #chat-send:disabled { opacity: .4; cursor: not-allowed; }
    #chat-char-count { font-size: 10px; color: var(--muted); padding: 0 4px 6px; text-align: right; }

    /* ── Voice (phase 4): mic, read-aloud toggle, replay ───────────────────── */
    #chat-tts {
      background: rgba(255,255,255,.18); border: none; color: white;
      border-radius: 8px; padding: 4px 8px; cursor: pointer; font-size: 15px;
    }
    #chat-tts.off { opacity: .55; }
    #chat-mic {
      background: var(--bg); color: var(--green); border: 1px solid var(--border);
      border-radius: 10px; padding: 0 11px; font-size: 18px; cursor: pointer; flex-shrink: 0;
    }
    #chat-mic:hover { border-color: var(--green2); }
    #chat-mic:disabled { opacity: .4; cursor: not-allowed; }
    #chat-mic.listening {
      background: #e53935; color: white; border-color: #e53935;
      animation: micPulse 1.2s ease-in-out infinite;
    }
    @keyframes micPulse {
      0%   { box-shadow: 0 0 0 0 rgba(229,57,53,.55); }
      70%  { box-shadow: 0 0 0 10px rgba(229,57,53,0); }
      100% { box-shadow: 0 0 0 0 rgba(229,57,53,0); }
    }
    #chat-voice-status {
      display: none; font-size: 11.5px; line-height: 1.4; color: var(--muted);
      padding: 6px 12px 0; border-top: 1px solid var(--border);
    }
    #chat-voice-status.show { display: block; }
    #chat-voice-status.error { color: #e53935; }
    #chat-voice-status.listening { color: #e53935; font-weight: 600; }
    /* Offline voice (2026-12-10): header indicator + "Download offline voice pack" button */
    #chat-voice-ind {
      display: inline-block; font-size: 10.5px; margin-top: 3px; padding: 1px 7px;
      border-radius: 10px; background: rgba(255,255,255,.16); cursor: default;
    }
    #chat-voice-ind:empty { display: none; }
    #chat-voicepack {
      display: none; margin: 6px 12px 0; padding: 6px 10px; font-size: 12px; cursor: pointer;
      background: var(--bg); color: var(--green); border: 1px dashed var(--green2); border-radius: 10px;
    }
    #chat-voicepack.show { display: block; }
    #chat-voicepack:disabled { opacity: .6; cursor: progress; }
    .replay-btn {
      background: none; border: 1px solid var(--border); color: var(--muted);
      border-radius: 12px; padding: 0 8px; font-size: 12px; line-height: 20px;
      cursor: pointer; margin: 0 4px;
    }
    .replay-btn:hover { color: var(--green); border-color: var(--green2); }
    .share-btn {
      background: none; border: 1px solid var(--border); border-radius: 12px; padding: 0 8px;
      font-size: 12px; line-height: 20px; cursor: pointer; margin: 0 4px 0 0;
    }
    .share-btn:hover { border-color: #25d366; }
    .replay-btn.speaking { color: white; background: var(--green2); border-color: var(--green2); }
    .no-tts #chat-tts, .no-tts .replay-btn, .no-tts .ac-suno { display: none; }

    /* ── Cards + farmer mode (phase 5) ────────────────────────────────────── */
    /* Panel never taller than the window; the message list is what shrinks. */
    #chat-panel { max-height: calc(100vh - 120px); }
    #chat-messages { max-height: min(460px, calc(100vh - 300px)); min-height: 120px; flex: 1 1 auto; }
    .msg.has-card { max-width: 100%; width: 100%; }
    .agri-card {
      width: 100%; box-sizing: border-box; margin-top: 4px;
      background: var(--surface); border: 1px solid var(--border); border-radius: 14px;
      padding: 12px; font-size: 13px; color: var(--text);
      box-shadow: 0 2px 8px rgba(0,0,0,.08);
    }
    .ac-head { display: flex; justify-content: space-between; gap: 8px; align-items: flex-start; }
    .ac-title { font-weight: 700; font-size: 14px; line-height: 1.35; }
    .ac-badge {
      flex-shrink: 0; font-size: 10.5px; font-weight: 700; border-radius: 10px; padding: 2px 8px;
      white-space: nowrap;
    }
    .ac-badge.demo { background: #fff3e0; color: #e65100; border: 1px solid #ffcc80; }
    .ac-badge.real { background: #e8f5e9; color: #1b5e20; border: 1px solid #a5d6a7; }
    .ac-row.gap { background: #fff8e1; color: #6d4c00; border-radius: 6px; padding: 6px 8px; }
    .ac-best {
      margin-top: 10px; padding: 10px 12px; border-radius: 12px;
      background: var(--green2); color: white;
    }
    .ac-best.loss { background: #c62828; }
    .ac-best .ac-k { font-size: 11px; opacity: .85; text-transform: uppercase; letter-spacing: .4px; }
    .ac-best .ac-mandi { font-size: 20px; font-weight: 800; margin: 2px 0 6px; }
    .ac-nums { display: flex; gap: 14px; flex-wrap: wrap; }
    .ac-nums .ac-v { font-size: 17px; font-weight: 800; }
    .ac-nums .ac-l { font-size: 11px; opacity: .85; }
    .ac-facts { margin-top: 6px; font-size: 12px; opacity: .92; }
    .ac-row {
      margin-top: 8px; padding: 7px 10px; border-radius: 10px;
      background: var(--bg); border: 1px solid var(--border); font-size: 12.5px; line-height: 1.45;
    }
    .ac-row b { color: var(--green); }
    .ac-row.focus { border-color: var(--accent); }
    .ac-compare { margin-top: 10px; }
    .ac-compare .ac-ct { font-size: 11.5px; color: var(--muted); font-weight: 600; margin-bottom: 6px; }
    .ac-bar-row { display: grid; grid-template-columns: 82px 1fr 78px; gap: 6px; align-items: center; margin: 5px 0; }
    .ac-bar-name { font-size: 12px; font-weight: 600; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .ac-bar-track { background: var(--bg); border: 1px solid var(--border); border-radius: 8px; height: 16px; overflow: hidden; }
    .ac-bar { height: 100%; background: #81c784; border-radius: 7px; min-width: 4px; }
    .ac-bar.best { background: var(--green2); }
    .ac-bar.neg { background: #ef9a9a; }
    .ac-bar-val { font-size: 12px; font-weight: 700; text-align: right; white-space: nowrap; }
    .ac-bar-val.neg { color: #c62828; }
    .ac-tag {
      display: inline-block; font-size: 9.5px; font-weight: 800; border-radius: 6px; padding: 0 4px;
      margin-left: 3px; background: var(--green2); color: white; vertical-align: middle;
    }
    .ac-tag.asked { background: var(--accent); }
    /* Nearby fallback card (no current data at the farmer's mandi) */
    .ac-status { margin-top: 8px; padding: 7px 10px; border-radius: 10px; background: #fff8e1; color: #6d4c00;
                 border: 1px solid #ffe082; font-size: 12.5px; line-height: 1.4; }
    .ac-nb { margin-top: 8px; border: 1px solid var(--border); border-radius: 10px; overflow: hidden; }
    .ac-nb-row { display: grid; grid-template-columns: 1fr auto; gap: 2px 8px; padding: 7px 10px;
                 border-top: 1px solid var(--border); font-size: 12.5px; line-height: 1.35; }
    .ac-nb-row:first-child { border-top: 0; }
    .ac-nb-row.best { background: #e8f5e9; }
    .ac-nb-row .nm { font-weight: 700; }
    .ac-nb-row .rt { text-align: right; font-weight: 800; color: var(--green); white-space: nowrap; }
    .ac-nb-row .sub { grid-column: 1 / -1; color: var(--muted); font-size: 11.5px; }
    .ac-sec { margin-top: 10px; font-size: 11.5px; color: var(--muted); font-weight: 600; }
    .ac-mini { margin: 3px 0 0; padding-left: 16px; font-size: 12px; line-height: 1.45; }
    .ac-msp { margin-top: 10px; padding: 7px 10px; border-radius: 10px; background: #fffde7;
              border: 1px solid #fff59d; font-size: 12px; line-height: 1.4; }
    /* Mandi overview card (all crops at one mandi: crop, price, date, source) */
    /* compare bars + trend line (market tools, 2026-12-03) */
    .cb-bars { margin-top: 8px; display: flex; flex-direction: column; gap: 8px; }
    .cb-row { font-size: 12.5px; }
    .cb-top { display: flex; justify-content: space-between; gap: 8px; }
    .cb-top b { color: var(--green); white-space: nowrap; }
    .cb-row .mk { color: var(--muted); font-size: 11px; margin-top: 2px; }
    .cb-track { height: 10px; border-radius: 5px; background: var(--border); margin-top: 3px; overflow: hidden; }
    .cb-track > span { display: block; height: 100%; background: #9ccc65; border-radius: 5px; }
    .cb-row.hi .cb-track > span { background: var(--green); }
    .cb-row.last .cb-track > span { background: #ffd54f; }
    .ac-hi-tag { font-size: 10.5px; font-weight: 700; color: #fff; background: var(--green); border-radius: 6px;
                 padding: 1px 5px; margin-left: 4px; }
    .ac-trend-now { display: flex; align-items: baseline; gap: 8px; margin-top: 6px; }
    .ac-trend-now b { font-size: 20px; color: var(--green); }
    .ac-arrow { font-size: 22px; font-weight: 800; }
    .ac-arrow.up { color: #2e7d32; } .ac-arrow.down { color: #c62828; } .ac-arrow.steady { color: #757575; }
    .ac-spark { width: 100%; height: 70px; margin-top: 6px; }
    .ac-spark-x { display: flex; justify-content: space-between; font-size: 10.5px; color: var(--muted); }
    /* sale card: one recommendation, amount in big text, why, local, cost breakdown (2026-12-03) */
    .sc-head { margin-top: 6px; font-size: 13px; font-weight: 700; }
    .sc-amt { font-size: 28px; font-weight: 800; color: var(--green); line-height: 1.15; margin-top: 2px; }
    .sc-per { font-size: 12px; color: var(--muted); }
    .sc-est { display: inline-block; margin-top: 4px; font-size: 11px; font-weight: 700; color: #6d4c00;
              background: #fff8e1; border: 1px solid #ffe082; border-radius: 6px; padding: 1px 6px; }
    .sc-why { margin-top: 8px; font-size: 12.5px; line-height: 1.45; }
    .sc-local { margin-top: 6px; font-size: 12.5px; padding: 6px 9px; border-radius: 9px; background: var(--bg);
                border: 1px solid var(--border); }
    .sc-rain { margin-top: 6px; font-size: 12.5px; padding: 6px 9px; border-radius: 9px; background: #e3f2fd;
               border: 1px solid #90caf9; }
    .sc-bd { margin-top: 8px; font-size: 12.5px; }
    .sc-bd summary { cursor: pointer; font-weight: 700; color: var(--accent); }
    .sc-bd table { width: 100%; border-collapse: collapse; margin-top: 4px; }
    .sc-bd td { padding: 3px 2px; border-top: 1px solid var(--border); }
    .sc-bd td:last-child { text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }
    .sc-bd tr.cost td:last-child { color: #c62828; }
    .sc-bd tr.net td, .sc-bd tr.total td { font-weight: 800; }
    .sc-bd tr.total td:last-child { color: var(--green); }
    .sc-bd ul { margin: 4px 0 0; padding-left: 16px; color: var(--muted); font-size: 11.5px; }
    .ac-chg { display: flex; justify-content: space-between; font-size: 12.5px; padding: 4px 0;
              border-bottom: 1px solid var(--border); }
    .ac-chg .up { color: #2e7d32; font-weight: 700; } .ac-chg .down { color: #c62828; font-weight: 700; }
    .ac-chg .steady { color: #757575; font-weight: 700; }
    .ac-ov { width: 100%; margin-top: 8px; border-collapse: collapse; font-size: 12.5px; }
    .ac-ov th { text-align: left; font-size: 11px; color: var(--muted); font-weight: 600;
                padding: 4px 6px; border-bottom: 1px solid var(--border); }
    .ac-ov td { padding: 6px; border-bottom: 1px solid var(--border); vertical-align: top; }
    .ac-ov td.pr { font-weight: 800; color: var(--green); white-space: nowrap; }
    .ac-ov td .mk { display: block; color: var(--muted); font-size: 11px; }
    .ac-ov tr.last td.pr { color: #8d6e00; }
    .ac-ov tr.msp td { background: #fffde7; }
    .ac-src { display: inline-block; font-size: 10.5px; font-weight: 700; border-radius: 6px; padding: 1px 5px;
              background: #e8f5e9; color: var(--green); white-space: nowrap; }
    .ac-src.last { background: #fff8e1; color: #8d6e00; }
    .ac-src.msp { background: #fff59d; color: #5d4600; }
    .ac-ov-hi { margin-top: 8px; padding: 7px 10px; border-radius: 10px; background: #e8f5e9;
                font-size: 12.5px; font-weight: 700; }
    .ac-suno {
      margin-top: 10px; width: 100%; min-height: 44px; border-radius: 12px; cursor: pointer;
      background: var(--bg); border: 2px solid var(--green2); color: var(--green);
      font-size: 15px; font-weight: 700; font-family: inherit;
    }
    .ac-suno.speaking { background: var(--green2); color: white; }
    .qr-chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
    .qr-chip {
      min-height: 38px; padding: 6px 12px; border-radius: 19px; cursor: pointer; font-size: 13px;
      background: var(--surface); border: 1px solid var(--green2); color: var(--green); font-family: inherit;
    }
    .qr-chip:hover { background: var(--green2); color: white; }

    #chat-toolbar { padding: 10px 12px 0; }
    #chat-farmer-btn {
      width: 100%; min-height: 44px; border-radius: 12px; cursor: pointer; font-family: inherit;
      background: var(--accent); color: white; border: none; font-size: 15px; font-weight: 700;
    }
    #chat-farmer {
      display: none; margin: 10px 12px 0; padding: 12px; border-radius: 14px;
      background: var(--bg); border: 1px solid var(--border);
    }
    #chat-farmer.open { display: block; }
    #chat-farmer .ff-title { font-size: 12px; color: var(--muted); margin-bottom: 8px; }
    #chat-farmer label { display: block; font-size: 12px; font-weight: 700; color: var(--text); margin: 8px 0 4px; }
    #chat-farmer select, #chat-farmer input {
      width: 100%; box-sizing: border-box; min-height: 44px; font-size: 16px; padding: 6px 10px;
      border-radius: 10px; border: 1px solid var(--border); background: var(--surface); color: var(--text);
      font-family: inherit;
    }
    #chat-farmer .ff-actions { display: flex; gap: 8px; margin-top: 12px; }
    #chat-farmer .ff-actions button {
      flex: 1; min-height: 46px; border-radius: 12px; font-size: 15px; font-weight: 700;
      cursor: pointer; font-family: inherit;
    }
    #ff-go { background: var(--green2); color: white; border: none; }
    #ff-cancel { background: var(--surface); color: var(--text); border: 1px solid var(--border); }

    /* ── Interactive conversation (phase 7) ─────────────────────────────── */
    #chat-hf {
      background: rgba(255,255,255,.18); border: none; color: white;
      border-radius: 8px; padding: 4px 8px; cursor: pointer; font-size: 15px; opacity: .55;
    }
    #chat-hf.on { opacity: 1; background: #e53935; }
    .opt-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(96px, 1fr)); gap: 6px; margin-top: 8px; width: 100%; }
    .msg.has-opts { max-width: 100%; width: 100%; }
    .opt-btn {
      min-height: 46px; padding: 6px 8px; border-radius: 12px; cursor: pointer; font-family: inherit;
      font-size: 14px; font-weight: 700; background: var(--surface); color: var(--green);
      border: 2px solid var(--green2); line-height: 1.25;
    }
    .opt-btn:hover, .opt-btn:focus-visible { background: var(--green2); color: white; }
    .opt-btn.other { border-style: dashed; color: var(--muted); border-color: var(--border); font-weight: 600; }
    .ac-qty { display: flex; align-items: center; gap: 6px; margin-top: 8px; font-size: 12px; color: var(--muted); }
    .ac-qty .lbl { flex: 1; font-weight: 600; }
    .ac-qty button {
      width: 40px; height: 40px; border-radius: 10px; border: 1px solid var(--green2); cursor: pointer;
      background: var(--surface); color: var(--green); font-size: 20px; font-weight: 800; line-height: 1;
    }
    .ac-qty input {
      width: 72px; height: 40px; box-sizing: border-box; text-align: center; font-size: 16px; font-weight: 700;
      border-radius: 10px; border: 1px solid var(--border); background: var(--surface); color: var(--text);
    }
    .ac-timing { margin-top: 10px; border: 1px solid var(--border); border-radius: 12px; overflow: hidden; }
    .ac-timing .tt { display: flex; justify-content: space-between; gap: 6px; align-items: center;
      padding: 6px 10px; background: var(--bg); font-size: 12px; font-weight: 700; }
    .ac-timing .tt .ac-badge { font-size: 10px; }
    .ac-trow { display: grid; grid-template-columns: 1fr auto; gap: 2px 8px; padding: 7px 10px;
      border-top: 1px solid var(--border); font-size: 12.5px; }
    .ac-trow.best { background: #e8f5e9; color: #1b5e20; }
    .ac-trow .w { font-weight: 700; }
    .ac-trow .v { font-weight: 800; text-align: right; white-space: nowrap; }
    .ac-trow .v.neg { color: #c62828; }
    .ac-trow .s { font-size: 11.5px; opacity: .8; }
    .ac-trow .s2 { font-size: 11.5px; text-align: right; white-space: nowrap; }
    .ac-share {
      margin-top: 8px; width: 100%; min-height: 44px; border-radius: 12px; cursor: pointer; border: none;
      background: #25d366; color: #073b1c; font-size: 15px; font-weight: 800; font-family: inherit;
    }
    .live-strip { margin-top: 8px; }
    .live-strip .ls-t { font-size: 11.5px; color: var(--muted); font-weight: 700; margin-bottom: 4px; }
    .live-strip .ls-row { display: flex; gap: 6px; overflow-x: auto; padding-bottom: 2px; }
    .ls-chip {
      flex: 0 0 auto; text-align: left; cursor: pointer; font-family: inherit; color: var(--text);
      background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 5px 9px;
      min-height: 44px; line-height: 1.25;
    }
    .ls-chip b { display: block; font-size: 13px; color: var(--green); }
    .ls-chip span { font-size: 11px; color: var(--muted); }

    /* Phones (380px wide and similar): full-screen panel, big tap targets */
    @media (max-width: 480px) {
      #chat-panel {
        right: 0; left: 0; bottom: 0; top: 0; width: 100vw; max-width: 100vw; max-height: none;
        height: 100vh; height: 100dvh; border-radius: 0; border: none;
      }
      body.chat-open #chat-fab { display: none; }
      #chat-messages { max-height: none; flex: 1; min-height: 0; }
      #chat-header { padding: 10px 12px; }
      #chat-close, #chat-tts, #chat-lang { min-height: 40px; min-width: 40px; font-size: 16px; }
      #chat-input { font-size: 16px; min-height: 44px; }
      #chat-send, #chat-mic { min-width: 48px; min-height: 48px; }
      #chat-suggestions { flex-wrap: nowrap; overflow-x: auto; padding-bottom: 2px; }
      .suggestion-btn { min-height: 38px; font-size: 13px; flex: 0 0 auto; max-width: 85%; }
      .msg { max-width: 92%; }
      .ac-bar-row { grid-template-columns: 74px 1fr 74px; }
      #chat-hf { min-height: 40px; min-width: 40px; font-size: 16px; }
      .opt-grid { grid-template-columns: repeat(2, 1fr); }
      .opt-btn { min-height: 50px; font-size: 15px; }
      .ac-qty button { width: 44px; height: 44px; }
    }
  </style>

  <!-- Floating button -->
  <button id="chat-fab" onclick="toggleChat()" title="Ask AgriBot" aria-label="Ask AgriBot">
    🌾
    <span class="badge" id="chat-badge">1</span>
  </button>

  <!-- Chat panel -->
  <div id="chat-panel">
    <div id="chat-header">
      <div>
        <div class="title" id="chat-title">🤖 AgriBot Assistant</div>
        <div class="subtitle" id="chat-subtitle">Ask about prices, profits & where to sell</div>
        <div id="chat-voice-ind" role="status" aria-live="polite"></div>
      </div>
      <div class="head-actions">
        <select id="chat-lang" onchange="setChatLang(this.value)" aria-label="Language" title="Language">
          <option value="en">English</option>
          <option value="hi">हिन्दी</option>
          <option value="pa">ਪੰਜਾਬੀ</option>
        </select>
        <button id="chat-hf" onclick="toggleHandsFree()" title="Hands-free" aria-label="Hands-free" aria-pressed="false" style="display:none">🗣️</button>
        <button id="chat-tts" onclick="toggleTts()" title="Read replies aloud" aria-label="Read replies aloud" aria-pressed="true">🔊</button>
        <button id="chat-close" onclick="toggleChat()" title="Close" aria-label="Close">✕</button>
      </div>
    </div>

    <div id="chat-toolbar">
      <button id="chat-farmer-btn" onclick="toggleFarmer()">👨‍🌾 Farmer mode</button>
    </div>
    <form id="chat-farmer" onsubmit="submitFarmer(event)">
      <div class="ff-title" id="ff-title">Quick advice: pick crop, quantity, mandi</div>
      <label for="ff-crop" id="ff-crop-l">Crop</label>
      <select id="ff-crop"></select>
      <label for="ff-qty" id="ff-qty-l">Quantity (quintal)</label>
      <input id="ff-qty" type="number" inputmode="decimal" min="1" max="100000" step="any" value="10" required>
      <label for="ff-origin" id="ff-origin-l">Your mandi</label>
      <select id="ff-origin"></select>
      <div class="ff-actions">
        <button type="button" id="ff-cancel" onclick="toggleFarmer(false)">Cancel</button>
        <button type="submit" id="ff-go">Show best mandi</button>
      </div>
    </form>

    <div id="chat-suggestions"></div>

    <div id="chat-messages"></div>
    <div id="chat-char-count">0 / 500</div>
    <div id="chat-voice-status" role="status" aria-live="polite"></div>
    <button id="chat-voicepack" type="button" onclick="installVoicePack()"></button>

    <div id="chat-input-row">
      <textarea id="chat-input" rows="1" placeholder="Ask about crops, prices, profits…"
        maxlength="500" onkeydown="chatKeyDown(event)" oninput="updateCharCount()"></textarea>
      <button id="chat-mic" onclick="toggleMic()" title="Speak your question" aria-label="Speak your question" style="display:none">🎤</button>
      <button id="chat-send" onclick="sendChat()" title="Send" aria-label="Send">➤</button>
    </div>
  </div>

  <!-- Chat UI strings in English / Hindi / Punjabi (from lang_data.py) -->
  <script src="/chat_i18n.js"></script>
  <!-- Mic / read-aloud fallback order (pure functions, tested with node) -->
  <script src="/voice_order.js"></script>
  <script>
  // ── Language (en / hi / pa) ─────────────────────────────────────────────────
  // English fallback in case /chat_i18n.js could not load: the chat must still work.
  const CHAT_I18N = window.AGRIBOT_I18N || {en: {
    lang_label: 'Language', title: '🤖 AgriBot Assistant',
    subtitle: 'Ask about prices, profits & where to sell',
    welcome: '👋 Namaste! I am AgriBot.\n\nAsk me where to sell your crop, check a profit calculation, or see forecast prices.',
    placeholder: 'Ask about crops, prices, profits…',
    suggestions: ['Where should I sell 10 quintal potato from Amritsar?',
                  'I bought tomato at 1800. Profit if I sell in Delhi at 2200?',
                  'How reliable are your predictions?'],
    based_on: '📊 Based on: ', no_response: 'Sorry, I could not get a response.',
    network_error: '⚠️ Network error. Please check the server is running.',
    fab_title: 'Ask AgriBot', send_title: 'Send', close_title: 'Close', tools: {},
    mic_title: 'Speak your question', mic_stop_title: 'Stop listening',
    listening: '🎙️ Listening… tap the mic again to stop', listening_placeholder: 'Listening…',
    voice_unsupported: '🎤 Voice input needs Google Chrome. Use Chrome for voice.',
    err_mic_denied: '🎤 Microphone permission is blocked. Allow the mic from the browser address bar and try again.',
    err_no_mic: '🎤 No microphone found. Please connect a mic and try again.',
    err_no_speech: '🎤 I did not hear anything. Tap the mic and speak again.',
    err_voice_network: '🎤 Voice input needs internet. Check the connection or type your question.',
    err_voice_generic: '🎤 Voice input stopped. Please try again or type your question.',
    tts_on_title: 'Read replies aloud: ON (tap to turn off)',
    tts_off_title: 'Read replies aloud: OFF (tap to turn on)',
    replay_title: 'Read this reply aloud', stop_speaking_title: 'Stop reading',
    pa_voice_note: 'ℹ️ No Punjabi voice on this device, so Punjabi replies are read with a Hindi voice.',
    tts_replace: [['/qtl', ' per quintal'], ['qtl', 'quintal']],
    tts_rupee: 'rupees', tts_paise: 'paise', tts_minus: 'minus',
    card: {for_qty: '{q} quintal', from: 'from {origin}', best_mandi: 'Best mandi',
           net_per_qtl: 'Net profit / quintal', net_loss_per_qtl: 'Net loss / quintal',
           total: 'Total for {q} quintal', total_loss: 'Total loss for {q} quintal',
           sell_price: 'Expected price', distance: 'Distance', days: 'Days', best_day: 'Best day to sell',
           compare: 'Top 3 mandis (net profit / quintal)', local: 'Price in {mandi} now',
           local_fc: 'forecast {amt}', your_pick: 'You asked about {mandi}', badge_demo: 'Demo data',
           badge_real: 'Real Agmarknet data', suno: '🔊 Suno', suno_title: 'Hear a short summary',
           km: 'km', per_q: '/qtl', badge_live: 'Live Agmarknet · {date}', live_price: "Today's price",
           range: 'range', no_price: 'No price today', not_reached: 'Agmarknet did not respond', prediction: 'Prediction (demo data)',
           prediction_real: 'Prediction (model)', net_today: 'You get / quintal',
           total_today: 'In hand for {q} quintal', compare_live: 'Top 3 today (you get / quintal)'},
    farmer_btn: '👨‍🌾 Farmer mode', farmer_title: 'Quick advice: pick crop, quantity, mandi',
    form_crop: 'Crop', form_qty: 'Quantity (quintal)', form_origin: 'Your mandi',
    form_go: 'Show best mandi', form_cancel: 'Cancel',
    form_query: 'Where should I sell {q} quintal {crop} from {origin}?',
    chip_and_in: 'And in {mandi}?', chip_when: 'When should I sell?', chip_accuracy: 'How accurate is this?',
    opt_other: '✏️ Other', other_placeholder: 'Type quantity in quintal, e.g. 12',
    hf_on_title: 'Hands-free ON (tap to turn off)', hf_off_title: 'Hands-free OFF (tap to turn on)',
    hf_on_status: '🗣️ Hands-free on: speak after each reply.', hf_off_status: '🗣️ Hands-free off.',
    strip_title: "📈 Today's mandi prices (Agmarknet)", strip_loading: "📈 Loading today's prices…"
  }};
  Object.assign(CHAT_I18N.en.card || {}, Object.assign({
    qty_label: 'Quantity (quintal)', qty_minus: 'Less', qty_plus: 'More',
    timing_title: 'Sell today or wait?', timing_today: 'Today', timing_in: 'In {n} days', timing_best: 'BEST',
    share: 'Share on WhatsApp', share_head: '🌾 AgriBot advice: {crop}',
    share_qty: 'Quantity: {q} quintal, from {origin}', share_from: 'From: {origin}', share_best: 'Best market: {mandi}',
    share_net: 'Net profit: {amt} per quintal', share_loss: 'Net loss: {amt} per quintal',
    share_total: 'Total for {q} quintal: {amt}', share_total_loss: 'Total loss for {q} quintal: {amt}',
    share_get: 'You get: {amt} per quintal (after transport, fee, loading)', share_get_total: 'In hand for {q} quintal: {amt}',
    share_src_live: "Data: today's real Agmarknet prices ({date})", share_src_demo: 'Data: prediction from demo (synthetic) data',
    share_src_real: 'Data: model prediction', share_date: 'Date: {date}'
  }, CHAT_I18N.en.card || {}));
  const CHAT_LANG_KEY = 'agribot_lang';
  let chatLang = 'en';
  try {
    const saved = localStorage.getItem(CHAT_LANG_KEY);
    if (saved && CHAT_I18N[saved]) chatLang = saved;
  } catch (e) { /* private mode / storage blocked: keep English */ }

  function L(key) {
    const cur = CHAT_I18N[chatLang] || CHAT_I18N.en;
    return (cur[key] !== undefined) ? cur[key] : CHAT_I18N.en[key];
  }

  function toolsText(toolsUsed) {
    const names = L('tools') || {};
    return L('based_on') + [...new Set(toolsUsed)].map(n => names[n] || n).join(', ');
  }

  // Re-label every chat UI string without reloading the page.
  function applyChatLang() {
    document.documentElement.setAttribute('data-chat-lang', chatLang);
    const sel = document.getElementById('chat-lang');
    sel.value = chatLang;
    sel.title = L('lang_label'); sel.setAttribute('aria-label', L('lang_label'));
    document.getElementById('chat-title').textContent = L('title');
    document.getElementById('chat-subtitle').textContent = L('subtitle');
    const input = document.getElementById('chat-input');
    input.placeholder = L('placeholder');
    input.setAttribute('lang', chatLang);
    document.getElementById('chat-send').title = L('send_title');
    document.getElementById('chat-close').title = L('close_title');
    const fab = document.getElementById('chat-fab');
    fab.title = L('fab_title'); fab.setAttribute('aria-label', L('fab_title'));

    const box = document.getElementById('chat-suggestions');
    box.innerHTML = '';
    (L('suggestions') || []).forEach(q => {
      const b = document.createElement('button');
      b.className = 'suggestion-btn';
      b.textContent = q;
      b.title = q;
      b.onclick = () => sendSuggestion(b);
      box.appendChild(b);
    });

    farmerApplyLang();

    // "Based on" lines of earlier replies follow the new language too.
    document.querySelectorAll('#chat-messages .tools-line').forEach(el => {
      try { el.textContent = toolsText(JSON.parse(el.dataset.tools || '[]')); } catch (e) {}
    });
    voiceApplyLang();
    // If only the welcome message is showing, swap it for the new language.
    const msgs = document.querySelectorAll('#chat-messages .msg');
    if (msgs.length === 1 && msgs[0].dataset.welcome === '1') {
      document.getElementById('chat-messages').innerHTML = '';
      chatHistory = [];
      pendingFlow = null;
      loadLiveStrip(appendMsg('assistant', L('welcome'), [], true));
    }
  }

  function setChatLang(lang) {
    if (!CHAT_I18N[lang]) lang = 'en';
    chatLang = lang;
    try { localStorage.setItem(CHAT_LANG_KEY, lang); } catch (e) { /* ignore */ }
    applyChatLang();
  }

  // ── State ───────────────────────────────────────────────────────────────────
  let chatHistory = [];
  let chatOpen    = false;
  let chatBusy    = false;
  let pendingFlow = null;   // open slot question from the last reply (sent back with the next message)

  // ── Toggle panel ────────────────────────────────────────────────────────────
  function toggleChat() {
    chatOpen = !chatOpen;
    document.getElementById('chat-panel').classList.toggle('open', chatOpen);
    document.body.classList.toggle('chat-open', chatOpen);
    // Setting textContent removes the badge span, so guard it (it used to throw here and skip the welcome).
    const badge = document.getElementById('chat-badge');
    if (badge) badge.style.display = 'none';
    document.getElementById('chat-fab').textContent = chatOpen ? '✕' : '🌾';
    if (!chatOpen) { stopSpeaking(); stopMic(true); if (handsFree) setHandsFree(false); }
    if (chatOpen && chatHistory.length === 0) {
      loadLiveStrip(appendMsg('assistant', L('welcome'), [], true));
    }
    if (chatOpen) setTimeout(() => document.getElementById('chat-input').focus(), 100);
  }

  // ── Char counter ─────────────────────────────────────────────────────────────
  function updateCharCount() {
    const len = document.getElementById('chat-input').value.length;
    document.getElementById('chat-char-count').textContent = len + ' / 500';
  }

  // ── Enter to send (Shift+Enter = newline) ────────────────────────────────────
  function chatKeyDown(e) {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendChat(); }
  }

  // ── Suggestion pill ──────────────────────────────────────────────────────────
  function sendSuggestion(btn) {
    document.getElementById('chat-input').value = btn.textContent.trim();
    updateCharCount();
    sendChat();
  }

  // ── Append a message bubble ──────────────────────────────────────────────────
  function appendMsg(role, text, toolsUsed, isWelcome, card, extra) {
    const box = document.getElementById('chat-messages');
    const wrap = document.createElement('div');
    wrap.className = 'msg ' + role;
    if (isWelcome) wrap.dataset.welcome = '1';

    const bubble = document.createElement('div');
    bubble.className = 'bubble';
    // Simple markdown-like: newlines → <br>, **bold**
    bubble.innerHTML = text
      .replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')
      .replace(/\*\*(.*?)\*\*/g,'<strong>$1</strong>')
      .replace(/\n/g,'<br>');
    wrap.appendChild(bubble);

    if (role === 'assistant') {
      // 🔊 replay: reads this reply again in the language its text is written in.
      // Server "speech" = the reply as plain spoken prose (speech_text.py, same numbers).
      wrap._speakText = (extra && extra.speech) || text;
      wrap._speakLang = detectTextLang(wrap._speakText);
      const rb = document.createElement('button');
      rb.className = 'replay-btn';
      rb.textContent = '🔊';
      rb.title = L('replay_title'); rb.setAttribute('aria-label', L('replay_title'));
      rb.onclick = () => {
        if (speakingBtn === rb) { stopSpeaking(); return; }
        speakText(wrap._speakText, wrap._speakLang, rb);
      };
      wrap.appendChild(rb);
      // Answers without a card (MSP, offer check, season, ...) get a small WhatsApp button next to 🔊.
      if (!card && !isWelcome && /\d/.test(text)) {
        try { wrap.appendChild(shareButton(() => replyShareText(text, null), true)); } catch (e) {}
      }
    }

    if (role === 'assistant' && card) {
      try {
        const cardEl = renderCard(card);
        if (!cardEl.querySelector('.ac-share')) cardEl.appendChild(shareButton(() => replyShareText(text, card)));
        wrap.appendChild(cardEl);
        wrap.classList.add('has-card');
      } catch (e) { /* a broken card must never hide the text reply */ }
    }
    if (role === 'assistant' && extra && extra.options) {
      try { wrap.appendChild(renderOptions(extra.options)); wrap.classList.add('has-opts'); } catch (e) {}
    }
    if (role === 'assistant' && !(extra && extra.options)) {
      try {
        if (extra && extra.followups && extra.followups.length) wrap.appendChild(renderFollowups(extra.followups));
        else if (card) wrap.appendChild(renderChips(card));
      } catch (e) { /* chips are optional */ }
    }

    if (toolsUsed && toolsUsed.length) {
      const tl = document.createElement('div');
      tl.className = 'tools-line';
      tl.dataset.tools = JSON.stringify(toolsUsed);
      tl.textContent = toolsText(toolsUsed);
      wrap.appendChild(tl);
    }
    box.appendChild(wrap);
    box.scrollTop = box.scrollHeight;
    chatHistory.push({role, content: text});
    return wrap;
  }

  // ── Typing indicator ─────────────────────────────────────────────────────────
  function showTyping() {
    const box = document.getElementById('chat-messages');
    const wrap = document.createElement('div');
    wrap.className = 'msg assistant'; wrap.id = 'typing-indicator';
    const bubble = document.createElement('div');
    bubble.className = 'bubble typing-bubble';
    bubble.innerHTML = '<div class="typing-dot"></div><div class="typing-dot"></div><div class="typing-dot"></div>';
    wrap.appendChild(bubble);
    box.appendChild(wrap);
    box.scrollTop = box.scrollHeight;
  }
  function hideTyping() {
    const el = document.getElementById('typing-indicator');
    if (el) el.remove();
  }

  // ── Send ─────────────────────────────────────────────────────────────────────
  // opts (optional): {text, form} — used by farmer mode and quick-reply chips.
  async function sendChat(opts) {
    if (chatBusy) return;
    opts = (opts && typeof opts === 'object' && !(opts instanceof Event)) ? opts : {};
    const input = document.getElementById('chat-input');
    const msg   = (opts.text || input.value).trim().slice(0, 500);
    if (!msg) return;
    document.querySelectorAll('#chat-messages .qr-chips, #chat-messages .opt-grid').forEach(el => el.remove());
    input.placeholder = L('placeholder');

    // Open panel if closed (e.g. triggered by suggestion)
    if (!chatOpen) toggleChat();

    stopSpeaking();
    if (micOn) stopMic(true);
    if (!opts.text) input.value = '';
    updateCharCount();
    appendMsg('user', msg, []);
    chatBusy = true;
    document.getElementById('chat-send').disabled = true;
    document.getElementById('chat-mic').disabled = true;
    showTyping();
    let spoke = false;

    try {
      const res = await fetch('/api/chat', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(Object.assign({
          message: msg,
          lang: chatLang,
          history: chatHistory.slice(-11, -1)   // last 10 (excluding the one just added)
        }, opts.form ? {form: opts.form} : (pendingFlow ? {pending: pendingFlow} : {})))
      });
      const data = await res.json();
      hideTyping();
      pendingFlow = data.pending || null;
      // "Punjabi mein bolo": the server switched the reply language; the picker follows.
      if (data.switch_lang && CHAT_I18N[data.switch_lang] && data.switch_lang !== chatLang) {
        setChatLang(data.switch_lang);
      }
      spoke = readAloud(appendMsg('assistant', data.reply || L('no_response'), data.tools_used || [], false, data.card,
                                  {options: data.options, followups: data.followups, speech: data.speech}));
    } catch (err) {
      hideTyping();
      spoke = readAloud(appendMsg('assistant', L('network_error'), []));
    } finally {
      chatBusy = false;
      document.getElementById('chat-send').disabled = false;
      document.getElementById('chat-mic').disabled = false;
      input.focus();
      hfAfterReply(spoke);
    }
  }

  // ══ Cards + farmer mode (phase 5). Every number shown is a string from the card JSON. ══
  const CHAT_SCOPE = window.AGRIBOT_SCOPE || {
    crops: ['Potato', 'Onion', 'Tomato', 'Wheat'],
    buy_mandis: ['Amritsar', 'Jalandhar', 'Ludhiana', 'Phagwara'],
    sell_mandis: ['Delhi', 'Chandigarh', 'Jaipur'], names: {}
  };
  const CROP_ICON = {Potato: '🥔', Onion: '🧅', Tomato: '🍅', Wheat: '🌾'};

  function CL(key) {                       // card label in the current language
    const c = L('card') || {};
    return (c[key] !== undefined) ? c[key] : ((CHAT_I18N.en.card || {})[key] || key);
  }
  function fill(tpl, vals) {
    return String(tpl || '').replace(/\{(\w+)\}/g, (m, k) => (vals[k] !== undefined ? vals[k] : m));
  }
  function localName(name, lang) {
    const n = (CHAT_SCOPE.names || {})[lang || chatLang] || {};
    return n[name] || name;
  }
  function el(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = text;
    return e;
  }
  function qtyText(q) { return String(Number(q)); }
  function unsign(s) { return String(s || '').replace(/^-/, ''); }   // "-₹127" -> "₹127" (label says loss)

  // ── Indian number format, same rule as chat_scope.fmt_inr (0 decimals for whole rupees, else 2) ──
  function round2(v) { return Math.round(Number(v) * 100) / 100; }
  function fmtINR(v) {
    v = round2(v);
    const sign = v < 0 ? '-' : '';
    const parts = Math.abs(v).toFixed(Number.isInteger(v) ? 0 : 2).split('.');
    let w = parts[0];
    if (w.length > 3) {
      let head = w.slice(0, -3); const tail = w.slice(-3), g = [];
      while (head.length > 2) { g.unshift(head.slice(-2)); head = head.slice(0, -2); }
      if (head) g.unshift(head);
      w = g.join(',') + ',' + tail;
    }
    return sign + '₹' + w + (parts[1] ? '.' + parts[1] : '');
  }
  // Total for q quintal from the card's per-quintal number (no server call, no LLM).
  // For the quantity the server used, its own string is shown unchanged.
  function totalFor(row, q, card) {
    if (!(q > 0)) return null;
    if (row.total_profit_inr && Number(q) === Number(card._q0)) return {v: Number(row.total_profit), s: row.total_profit_inr};
    const v = round2(Number(row.net_profit_per_qtl) * q);
    return {v: v, s: fmtINR(v)};
  }

  // Nearby fallback card: every text and number is a ready string from the server (nearest_mandi.py).
  function renderNearbyCard(card) {
    const box = el('div', 'agri-card');
    const head = el('div', 'ac-head');
    let title = (CROP_ICON[card.crop] || '🌱') + ' ' + card.crop_label;
    if (card.qty_label) title += ' · ' + card.qty_label;
    head.appendChild(el('div', 'ac-title', title + ' · ' + fill(CL('from'), {origin: card.origin_label})));
    if (card.data_source === 'real') head.appendChild(el('span', 'ac-badge real', CL('badge_real')));
    box.appendChild(head);
    if (card.status) box.appendChild(el('div', 'ac-status', '⚠️ ' + card.status));
    const b = card.best;
    if (b) {
      const best = el('div', 'ac-best');
      best.appendChild(el('div', 'ac-k', card.best_title));
      best.appendChild(el('div', 'ac-mandi', '🏆 ' + b.label));
      const nums = el('div', 'ac-nums');
      const n1 = el('div');
      n1.appendChild(el('div', 'ac-v', b.net_inr));
      n1.appendChild(el('div', 'ac-l', card.get_label));
      nums.appendChild(n1);
      if (b.total_inr && card.total_label) {
        const n2 = el('div');
        n2.appendChild(el('div', 'ac-v', b.total_inr));
        n2.appendChild(el('div', 'ac-l', card.total_label));
        nums.appendChild(n2);
      }
      best.appendChild(nums);
      best.appendChild(el('div', 'ac-facts', '📍 ' + b.km_label + ' · ' + b.price_inr + ' · ' + b.src_label));
      box.appendChild(best);
    }
    if ((card.rows || []).length) {
      box.appendChild(el('div', 'ac-sec', card.rows_title));
      const tbl = el('div', 'ac-nb');
      card.rows.forEach((r, i) => {
        const row = el('div', 'ac-nb-row' + (r.is_best ? ' best' : ''));
        row.appendChild(el('div', 'nm', (i + 1) + '. ' + r.label + (r.is_best ? ' 🏆' : '')));
        row.appendChild(el('div', 'rt', r.net_inr));
        row.appendChild(el('div', 'sub', r.km_label + ' · ' + r.price_inr + ' · ' + r.src_label
                                         + (r.total_inr && card.total_label ? ' · ' + r.total_inr + ' ' + card.total_label : '')));
        tbl.appendChild(row);
      });
      box.appendChild(tbl);
    }
    if ((card.district || []).length) {
      box.appendChild(el('div', 'ac-sec', card.district_title));
      const ul = el('ul', 'ac-mini');
      card.district.forEach(d => ul.appendChild(el('li', null, d.label + ': ' + d.price_inr + ' · ' + d.when)));
      box.appendChild(ul);
    }
    box.appendChild(el('div', 'ac-sec', card.live_title));
    if ((card.live || []).length) {
      const ul = el('ul', 'ac-mini');
      card.live.forEach(o => ul.appendChild(el('li', null, o.label + ': ' + o.price_inr + (o.km_label ? ' · ' + o.km_label : ''))));
      box.appendChild(ul);
    }
    if (card.msp) box.appendChild(el('div', 'ac-msp', card.msp));
    if (card.note) box.appendChild(el('div', 'ac-facts', card.note));
    if (card.summary) {
      const sb = el('button', 'ac-suno', CL('suno'));
      sb.type = 'button';
      sb.title = CL('suno_title');
      sb.onclick = () => {
        if (speakingBtn === sb) { stopSpeaking(); return; }
        speakText(card.summary, card.lang || chatLang, sb);
      };
      box.appendChild(sb);
    }
    return box;
  }

  // Mandi overview card: crop | price | date | source. Every text and number is a ready string from the server.
  function renderOverviewCard(card) {
    const box = el('div', 'agri-card');
    const head = el('div', 'ac-head');
    head.appendChild(el('div', 'ac-title', '📋 ' + card.title + ' · ' + card.place));
    head.appendChild(el('span', 'ac-badge real', CL('badge_real')));
    box.appendChild(head);
    if (card.live_note) box.appendChild(el('div', 'ac-status', card.live_note));
    const table = (rows, withSrc) => {
      const tbl = el('table', 'ac-ov');
      const thead = el('tr');
      (card.cols || []).forEach((c, i) => { if (withSrc || i < 3) thead.appendChild(el('th', null, c)); });
      tbl.appendChild(thead);
      rows.forEach(r => {
        const tr = el('tr', r.src === 'last' ? 'last' : (r.src === 'msp' ? 'msp' : null));
        const c1 = el('td', null, (r.icon ? r.icon + ' ' : '') + r.label);
        if (r.market && r.src !== 'msp') c1.appendChild(el('span', 'mk', r.market));
        tr.appendChild(c1);
        tr.appendChild(el('td', 'pr', r.price_inr));
        tr.appendChild(el('td', null, r.date_label));
        if (withSrc) {
          const c4 = el('td');
          if (r.src_label) c4.appendChild(el('span', 'ac-src ' + (r.src || ''), r.src_label));
          tr.appendChild(c4);
        }
        tbl.appendChild(tr);
      });
      return tbl;
    };
    box.appendChild(table(card.rows || [], true));
    if (card.highest) box.appendChild(el('div', 'ac-ov-hi', card.highest));
    if ((card.others || []).length) {
      box.appendChild(el('div', 'ac-sec', card.others_title));
      box.appendChild(table(card.others, false));
      if (card.others_more > 0) box.appendChild(el('div', 'ac-facts', '+' + card.others_more));
    }
    if (card.msp) box.appendChild(el('div', 'ac-msp', card.msp));
    if (card.source) box.appendChild(el('div', 'ac-facts', card.source));
    if (card.summary) {
      const sb = el('button', 'ac-suno', CL('suno'));
      sb.type = 'button';
      sb.title = CL('suno_title');
      sb.onclick = () => {
        if (speakingBtn === sb) { stopSpeaking(); return; }
        speakText(card.summary, card.lang || chatLang, sb);
      };
      box.appendChild(sb);
    }
    return box;
  }

  function suno(box, card) {
    if (!card.summary) return;
    const sb = el('button', 'ac-suno', CL('suno'));
    sb.type = 'button';
    sb.title = CL('suno_title');
    sb.onclick = () => {
      if (speakingBtn === sb) { stopSpeaking(); return; }
      speakText(card.summary, card.lang || chatLang, sb);
    };
    box.appendChild(sb);
  }

  // Compare card: one bar per mandi (price, market, date, source, km); the highest is marked.
  function renderCompareCard(card) {
    const box = el('div', 'agri-card');
    const head = el('div', 'ac-head');
    head.appendChild(el('div', 'ac-title', '📊 ' + card.title));
    head.appendChild(el('span', 'ac-badge real', CL('badge_real')));
    box.appendChild(head);
    const bars = el('div', 'cb-bars');
    const max = Number(card.max) || 1;
    (card.rows || []).forEach(r => {
      const row = el('div', 'cb-row' + (r.highest ? ' hi' : '') + (r.src === 'last' ? ' last' : ''));
      const top = el('div', 'cb-top');
      const left = el('span', null, r.mandi_label);
      if (r.highest) left.appendChild(el('span', 'ac-hi-tag', card.high_label));
      top.appendChild(left);
      top.appendChild(el('b', null, r.price_inr));
      row.appendChild(top);
      const bar = el('div', 'cb-track');
      const fillEl = el('span');
      fillEl.style.width = Math.max(4, Math.round(100 * Number(r.price) / max)) + '%';
      bar.appendChild(fillEl);
      row.appendChild(bar);
      const meta = [r.market, r.date_label, r.km_label].filter(Boolean).join(' · ');
      const mk = el('div', 'mk', meta + ' ');
      mk.appendChild(el('span', 'ac-src ' + (r.src || ''), r.src_label));
      row.appendChild(mk);
      bars.appendChild(row);
    });
    box.appendChild(bars);
    if (card.note) box.appendChild(el('div', 'ac-facts', card.note));
    if (card.source) box.appendChild(el('div', 'ac-facts', card.source));
    suno(box, card);
    return box;
  }

  // Trend card: recorded daily prices as a line, the latest price with an arrow, and the changes.
  function renderTrendCard(card) {
    const box = el('div', 'agri-card');
    const head = el('div', 'ac-head');
    head.appendChild(el('div', 'ac-title', '📈 ' + card.title));
    head.appendChild(el('span', 'ac-badge real', CL('badge_real')));
    box.appendChild(head);
    const now = el('div', 'ac-trend-now');
    now.appendChild(el('b', null, card.latest_inr));
    now.appendChild(el('span', 'ac-arrow ' + (card.direction || 'steady'), card.arrow || ''));
    now.appendChild(el('span', 'mk', card.latest_date));
    box.appendChild(now);
    const pts = (card.points || []).map(p => Number(p[1]));
    if (pts.length > 1) {
      const W = 300, H = 70, pad = 4;
      const lo = Math.min(...pts), hi = Math.max(...pts), span = (hi - lo) || 1;
      const xy = pts.map((v, i) => [pad + i * (W - 2 * pad) / (pts.length - 1), H - pad - (v - lo) * (H - 2 * pad) / span]);
      const ns = 'http://www.w3.org/2000/svg';
      const svg = document.createElementNS(ns, 'svg');
      svg.setAttribute('viewBox', '0 0 ' + W + ' ' + H);
      svg.setAttribute('preserveAspectRatio', 'none');
      svg.setAttribute('class', 'ac-spark');
      const line = document.createElementNS(ns, 'polyline');
      line.setAttribute('points', xy.map(p => p[0].toFixed(1) + ',' + p[1].toFixed(1)).join(' '));
      line.setAttribute('fill', 'none');
      line.setAttribute('stroke', card.direction === 'down' ? '#c62828' : (card.direction === 'up' ? '#2e7d32' : '#757575'));
      line.setAttribute('stroke-width', '2');
      line.setAttribute('vector-effect', 'non-scaling-stroke');
      svg.appendChild(line);
      const dot = document.createElementNS(ns, 'circle');
      const last = xy[xy.length - 1];
      dot.setAttribute('cx', last[0]); dot.setAttribute('cy', last[1]); dot.setAttribute('r', '3');
      dot.setAttribute('fill', line.getAttribute('stroke'));
      svg.appendChild(dot);
      box.appendChild(svg);
      const xl = el('div', 'ac-spark-x');
      xl.appendChild(el('span', null, card.first_label));
      xl.appendChild(el('span', null, card.last_label));
      box.appendChild(xl);
    }
    (card.changes || []).forEach(c => {
      const row = el('div', 'ac-chg');
      row.appendChild(el('span', null, c.label + ' (' + c.was + ')'));
      row.appendChild(el('span', c.dir, c.arrow + ' ' + c.value));
      box.appendChild(row);
    });
    if (card.source) box.appendChild(el('div', 'ac-facts', card.source));
    suno(box, card);
    return box;
  }

  // Sale card: ONE recommendation with the amount in big text, a why line, the local option, and an
  // expandable cost breakdown (every number comes from sell_advisor / cost_model in the card JSON).
  function renderSaleCard(card) {
    const box = el('div', 'agri-card');
    const head = el('div', 'ac-head');
    head.appendChild(el('div', 'ac-title', card.title));
    const real = card.data_source === 'real';
    if (real) head.appendChild(el('span', 'ac-badge real', CL('badge_real')));
    else if (card.data_source === 'synthetic') head.appendChild(el('span', 'ac-badge demo', CL('badge_demo')));
    box.appendChild(head);
    box.appendChild(el('div', 'sc-head', card.headline));
    box.appendChild(el('div', 'sc-amt', card.amount_inr));
    box.appendChild(el('div', 'sc-per', card.per_qtl));
    if (card.estimate) box.appendChild(el('div', 'sc-est', card.estimate));
    if (card.why) box.appendChild(el('div', 'sc-why', card.why));
    if (card.local) box.appendChild(el('div', 'sc-local', card.local));
    if (card.weather) box.appendChild(el('div', 'sc-rain', card.weather));
    if (card.msp) box.appendChild(el('div', 'ac-msp', card.msp));
    if ((card.breakdown || []).length) {
      const det = document.createElement('details');
      det.className = 'sc-bd';
      det.appendChild(el('summary', null, card.breakdown_title));
      const tb = document.createElement('table');
      card.breakdown.forEach(r => {
        const tr = document.createElement('tr');
        tr.className = r.kind || '';
        tr.appendChild(el('td', null, r.label));
        tr.appendChild(el('td', null, r.value));
        tb.appendChild(tr);
      });
      det.appendChild(tb);
      if ((card.assumptions || []).length) {
        det.appendChild(el('div', 'ac-sec', card.assume_title));
        const ul = document.createElement('ul');
        card.assumptions.forEach(a => ul.appendChild(el('li', null, a)));
        det.appendChild(ul);
      }
      box.appendChild(det);
    }
    if (card.source) box.appendChild(el('div', 'ac-facts', card.source));
    suno(box, card);
    return box;
  }

  // WhatsApp share (restored 2026-12-10): every card type gets the button; the text is built when tapped.
  function openWhatsApp(text) {
    const url = 'https://wa.me/?text=' + encodeURIComponent(text);
    const w = window.open(url, '_blank', 'noopener');
    if (!w) location.href = url;
  }
  function shareButton(getText, small) {
    const sh = el('button', small ? 'share-btn' : 'ac-share', small ? '🟢' : '🟢 ' + CL('share'));
    sh.type = 'button';
    sh.title = CL('share'); sh.setAttribute('aria-label', CL('share'));
    sh.onclick = () => { try { openWhatsApp(getText()); } catch (e) {} };
    return sh;
  }
  // Share text for cards without their own builder (sale, nearby, compare, trend, overview) and for
  // card-less answers: the reply exactly as shown (same numbers), WhatsApp bold, plus the date.
  function replyShareText(text, card) {
    const name = card ? (card.crop_label ? (CROP_ICON[card.crop] || '') + ' ' + card.crop_label : (card.title || '')) : '';
    const head = name ? fill(CL('share_head'), {crop: String(name).trim()}) : '🌾 AgriBot';
    const body = String(text || '').replace(/\*\*(.*?)\*\*/g, '*$1*').trim();
    const date = (card && card.as_of) || new Date().toISOString().slice(0, 10);
    return [head, body, fill(CL('share_date'), {date: date})].join('\n');
  }

  function renderCard(card) {
    if (card && card.type === 'sale') return renderSaleCard(card);
    if (card && card.type === 'nearby') return renderNearbyCard(card);
    if (card && card.type === 'compare') return renderCompareCard(card);
    if (card && card.type === 'trend') return renderTrendCard(card);
    if (card && card.type === 'overview') return renderOverviewCard(card);
    const box = el('div', 'agri-card');
    if (card._q0 === undefined) card._q0 = card.quantity_qtl || null;
    const updaters = [];                      // re-run when the farmer changes the quantity
    const setQty = (q) => {
      q = Number(q);
      card.quantity_qtl = (q > 0 && q <= 100000) ? q : null;
      updaters.forEach(fn => { try { fn(card.quantity_qtl); } catch (e) {} });
    };
    const head = el('div', 'ac-head');
    const titleEl = el('div', 'ac-title');
    updaters.push(q => {
      let title = (CROP_ICON[card.crop] || '🌱') + ' ' + card.crop_label;
      if (q) title += ' · ' + fill(CL('for_qty'), {q: qtyText(q)});
      titleEl.textContent = title + ' · ' + fill(CL('from'), {origin: card.origin_label});
    });
    head.appendChild(titleEl);
    if (card.live) head.appendChild(el('span', 'ac-badge real', fill(CL('badge_live'), {date: card.live_date})));
    else if (card.data_source === 'synthetic') head.appendChild(el('span', 'ac-badge demo', CL('badge_demo')));
    else if (card.data_source === 'real') head.appendChild(el('span', 'ac-badge real', CL('badge_real')));
    box.appendChild(head);

    // Quantity stepper: −/+ or a typed value; totals below are recomputed in the browser.
    const qrow = el('div', 'ac-qty');
    qrow.appendChild(el('span', 'lbl', '⚖️ ' + CL('qty_label')));
    const minus = el('button', null, '−'), plus = el('button', null, '+');
    minus.type = plus.type = 'button';
    minus.title = CL('qty_minus'); minus.setAttribute('aria-label', CL('qty_minus'));
    plus.title = CL('qty_plus'); plus.setAttribute('aria-label', CL('qty_plus'));
    const qin = document.createElement('input');
    qin.type = 'number'; qin.inputMode = 'decimal'; qin.min = '1'; qin.max = '100000'; qin.step = 'any';
    qin.setAttribute('aria-label', CL('qty_label'));
    const step = (d) => {
      const cur = Number(card.quantity_qtl) || 0;
      const next = cur ? Math.max(1, Math.round(cur) + d) : 10;   // empty: start at 10
      setQty(next);
    };
    minus.onclick = () => step(-1);
    plus.onclick = () => step(+1);
    qin.oninput = () => { const v = parseFloat(qin.value); if (v > 0) setQty(v); };
    qin.onchange = () => { const v = parseFloat(qin.value); setQty(v > 0 ? v : 0); };
    updaters.push(q => { if (document.activeElement !== qin) qin.value = q ? String(Number(q)) : ''; });
    qrow.appendChild(minus); qrow.appendChild(qin); qrow.appendChild(plus);
    box.appendChild(qrow);

    // Every trip loses money after costs: lead with "sell locally" (numbers from the card JSON)
    const sl = card.sell_local;
    if (sl) {
      const lb = el('div', 'ac-best');
      lb.appendChild(el('div', 'ac-k', CL('sell_local')));
      lb.appendChild(el('div', 'ac-mandi', '🏪 ' + sl.label));
      const lnums = el('div', 'ac-nums');
      const l1 = el('div');
      l1.appendChild(el('div', 'ac-v', sl.price_inr));
      l1.appendChild(el('div', 'ac-l', CL('local_price_lbl')));
      lnums.appendChild(l1);
      const l2 = el('div'), l2v = el('div', 'ac-v'), l2l = el('div', 'ac-l');
      l2.appendChild(l2v); l2.appendChild(l2l); lnums.appendChild(l2);
      updaters.push(q => {
        const tot = totalFor(sl, q, card);
        l2.style.display = tot ? '' : 'none';
        if (!tot) return;
        l2v.textContent = tot.s;
        l2l.textContent = fill(CL('local_value'), {q: qtyText(q)});
      });
      lb.appendChild(lnums);
      lb.appendChild(el('div', 'ac-facts', fill(CL('trip_less'), {mandi: card.best.label, amt: unsign(card.best.net_profit_per_qtl_inr)})));
      box.appendChild(lb);
    }

    // Best mandi (highlighted); hidden when the card leads with "sell locally"
    const b = card.best;
    const loss = Number(b.net_profit_per_qtl) < 0;
    const best = el('div', 'ac-best' + (loss ? ' loss' : ''));
    best.appendChild(el('div', 'ac-k', CL('best_mandi')));
    best.appendChild(el('div', 'ac-mandi', '🏆 ' + b.label));
    const nums = el('div', 'ac-nums');
    const n1 = el('div');
    n1.appendChild(el('div', 'ac-v', unsign(b.net_profit_per_qtl_inr)));
    n1.appendChild(el('div', 'ac-l', card.live ? CL('net_today') : CL(loss ? 'net_loss_per_qtl' : 'net_per_qtl')));
    nums.appendChild(n1);
    const n2 = el('div'), n2v = el('div', 'ac-v'), n2l = el('div', 'ac-l');
    n2.appendChild(n2v); n2.appendChild(n2l); nums.appendChild(n2);
    updaters.push(q => {
      const tot = totalFor(b, q, card);
      n2.style.display = tot ? '' : 'none';
      if (!tot) return;
      n2v.textContent = unsign(tot.s);
      n2l.textContent = fill(CL(card.live ? 'total_today' : (tot.v < 0 ? 'total_loss' : 'total')), {q: qtyText(q)});
    });
    best.appendChild(nums);
    if (card.live) {
      best.appendChild(el('div', 'ac-facts',
        CL('live_price') + ' ' + b.live_price_inr + CL('per_q') + ' (' + CL('range') + ' ' +
        b.range_min_inr + '–' + b.range_max_inr + ') · ' + b.distance_km + ' ' + CL('km')));
    } else {
      best.appendChild(el('div', 'ac-facts',
        CL('sell_price') + ' ' + b.forecast_price_inr + CL('per_q') + ' · ' +
        b.distance_km + ' ' + CL('km') + ' · ' + b.days_held + ' ' + CL('days')));
    }
    if (!sl) box.appendChild(best);

    // Live card: mandis with no Agmarknet price today, the model's prediction, the gap note
    if (card.live && card.no_price_today && card.no_price_today.length) {
      const r = el('div', 'ac-row');
      r.appendChild(el('b', null, '🚫 ' + CL('no_price') + ': '));
      r.appendChild(document.createTextNode(card.no_price_today.join(', ')));
      box.appendChild(r);
    }
    if (card.live && card.not_reached && card.not_reached.length) {
      const r = el('div', 'ac-row');
      r.appendChild(el('b', null, '⏳ ' + CL('not_reached') + ': '));
      r.appendChild(document.createTextNode(card.not_reached.join(', ')));
      box.appendChild(r);
    }
    if (card.live && card.predicted) {
      const pr = card.predicted;
      const r = el('div', 'ac-row');
      r.appendChild(el('b', null, '🔮 ' + CL(pr.synthetic ? 'prediction' : 'prediction_real') + ': '));
      r.appendChild(document.createTextNode(pr.sell_local ? fill(CL('sell_local'), {})
                                                         : pr.mandi_label + ' · ' + pr.forecast_price_inr + CL('per_q')));
      box.appendChild(r);
    }
    if (card.live && card.gap_note) box.appendChild(el('div', 'ac-row gap', card.gap_note));

    // The mandi the farmer asked about ("aur Delhi mein?")
    if (card.focus) {
      const f = card.focus;
      const r = el('div', 'ac-row focus');
      r.appendChild(el('b', null, fill(CL('your_pick'), {mandi: f.label}) + ': '));
      const ft = document.createTextNode('');
      r.appendChild(ft);
      updaters.push(q => {
        let t = f.net_profit_per_qtl_inr + CL('per_q');
        const tot = totalFor(f, q, card);
        if (tot) t += ' · ' + fill(CL('total'), {q: qtyText(q)}) + ' ' + tot.s;
        ft.textContent = t + ' · ' + f.distance_km + ' ' + CL('km');
      });
      box.appendChild(r);
    }

    // Sell today or wait? (from best_time_to_sell results; hidden when that data is missing)
    if (card.timing && card.timing.rows && card.timing.rows.length) {
      const tm = card.timing;
      const sec = el('div', 'ac-timing');
      const tt = el('div', 'tt');
      tt.appendChild(el('span', null, '⏳ ' + CL('timing_title')));
      tt.appendChild(el('span', 'ac-badge ' + (tm.synthetic ? 'demo' : 'real'), CL(tm.synthetic ? 'prediction' : 'prediction_real')));
      sec.appendChild(tt);
      tm.rows.forEach(r => {
        const neg = Number(r.net_profit_per_qtl) < 0;
        const row = el('div', 'ac-trow' + (r.is_best && !tm.all_loss ? ' best' : ''));
        const when = r.days_ahead === 0 ? CL('timing_today') : fill(CL('timing_in'), {n: r.days_ahead});
        const w = el('div', 'w', when + (r.is_best && !tm.all_loss ? ' ★ ' + CL('timing_best') : ''));
        row.appendChild(w);
        row.appendChild(el('div', 'v' + (neg ? ' neg' : ''), r.net_profit_per_qtl_inr + CL('per_q')));
        row.appendChild(el('div', 's', r.label + (r.date ? ' · ' + r.date : '')));
        const tv = el('div', 's2');
        row.appendChild(tv);
        updaters.push(q => {
          const tot = totalFor(r, q, card);
          tv.textContent = tot ? fill(CL(tot.v < 0 ? 'total_loss' : 'total'), {q: qtyText(q)}) + ' ' + unsign(tot.s) : '';
        });
        sec.appendChild(row);
      });
      if (tm.all_loss && tm.all_loss_note) sec.appendChild(el('div', 'ac-row', tm.all_loss_note));
      box.appendChild(sec);
    }

    // Best day to sell (hidden when table_best_time_to_sell.csv is missing; the section above replaces it)
    if (card.best_time && !card.timing) {
      const bt = card.best_time;
      const r = el('div', 'ac-row');
      r.appendChild(el('b', null, '📅 ' + CL('best_day') + ': '));
      r.appendChild(document.createTextNode(
        [bt.advice_label, bt.date, bt.mandi_label].filter(Boolean).join(' · ')));
      box.appendChild(r);
    }

    // Price at the farmer's own mandi (hidden when table_multi_mandi_comparison.csv is missing)
    if (card.local) {
      const r = el('div', 'ac-row');
      r.appendChild(el('b', null, '🏪 ' + fill(CL('local'), {mandi: card.local.label}) + ': '));
      let t = card.local.current_price_inr + CL('per_q');
      if (card.local.forecast_price_inr) t += ' (' + fill(CL('local_fc'), {amt: card.local.forecast_price_inr}) + ')';
      r.appendChild(document.createTextNode(t));
      box.appendChild(r);
    }

    // Top-3 comparison: plain-CSS bars, width = |net profit| relative to the largest
    const rows = card.comparison || [];
    if (rows.length > 1) {
      const cmp = el('div', 'ac-compare');
      cmp.appendChild(el('div', 'ac-ct', '📊 ' + CL(card.live ? 'compare_live' : (sl ? 'compare_local' : 'compare'))));
      const maxAbs = Math.max(...rows.map(r => Math.abs(Number(r.net_profit_per_qtl)) || 0), 1);
      rows.forEach(r => {
        const neg = Number(r.net_profit_per_qtl) < 0;
        const line = el('div', 'ac-bar-row');
        const name = el('div', 'ac-bar-name', r.label);
        if (r.is_best && !sl) name.appendChild(el('span', 'ac-tag', '★'));
        if (r.is_focus) name.appendChild(el('span', 'ac-tag asked', '?'));
        name.title = r.label;
        line.appendChild(name);
        const track = el('div', 'ac-bar-track');
        const bar = el('div', 'ac-bar' + (r.is_best ? ' best' : '') + (neg ? ' neg' : ''));
        bar.style.width = Math.max(4, Math.round(Math.abs(Number(r.net_profit_per_qtl)) / maxAbs * 100)) + '%';
        track.appendChild(bar);
        line.appendChild(track);
        line.appendChild(el('div', 'ac-bar-val' + (neg ? ' neg' : ''), r.net_profit_per_qtl_inr));
        cmp.appendChild(line);
      });
      box.appendChild(cmp);
    }

    // 🔊 Suno: one-line localized summary (built on the server from the same numbers;
    // after a quantity change the total sentence is rebuilt from the server's template)
    if (card.summary) {
      const sb = el('button', 'ac-suno', CL('suno'));
      sb.type = 'button';
      sb.title = CL('suno_title');
      sb.onclick = () => {
        if (speakingBtn === sb) { stopSpeaking(); return; }
        speakText(cardSummary(card), card.lang || chatLang, sb);
      };
      box.appendChild(sb);
    }

    // WhatsApp share: localized summary with crop, quantity, best market, net amount, data source, date
    box.appendChild(shareButton(() => shareText(card)));

    setQty(card.quantity_qtl);
    return box;
  }

  function cardSummary(card) {
    const q = card.quantity_qtl;
    if (!card.summary_head || Number(q || 0) === Number(card._q0 || 0)) return card.summary;
    const row = card[card.summary_net_key || 'best'] || card.best;
    let s = card.summary_head;
    const tot = totalFor(row, q, card);
    if (tot && card.summary_total_tpl) {
      s += ' ' + fill(card.summary_total_tpl[tot.v < 0 ? 'loss' : 'profit'], {q: qtyText(q), amt: unsign(tot.s)});
    }
    if (card.summary_tail) s += ' ' + card.summary_tail;
    return s;
  }

  function shareText(card) {
    const b = card.best, q = card.quantity_qtl;
    const neg = Number(b.net_profit_per_qtl) < 0;
    const lines = [fill(CL('share_head'), {crop: (CROP_ICON[card.crop] || '') + ' ' + card.crop_label})];
    lines.push(q ? fill(CL('share_qty'), {q: qtyText(q), origin: card.origin_label})
                 : fill(CL('share_from'), {origin: card.origin_label}));
    const sl = card.sell_local;
    if (sl) {
      lines.push(fill(CL('share_local'), {origin: sl.label, amt: sl.price_inr}));
      const lt = totalFor(sl, q, card);
      if (lt) lines.push(fill(CL('share_local_total'), {q: qtyText(q), amt: lt.s}));
      lines.push(fill(CL('trip_less'), {mandi: b.label, amt: unsign(b.net_profit_per_qtl_inr)}));
    } else {
      lines.push(fill(CL('share_best'), {mandi: b.label}));
      if (card.live) lines.push(fill(CL('share_get'), {amt: b.net_profit_per_qtl_inr}));
      else lines.push(fill(CL(neg ? 'share_loss' : 'share_net'), {amt: unsign(b.net_profit_per_qtl_inr)}));
    }
    const tot = sl ? null : totalFor(b, q, card);
    if (tot) {
      lines.push(card.live ? fill(CL('share_get_total'), {q: qtyText(q), amt: tot.s})
                           : fill(CL(tot.v < 0 ? 'share_total_loss' : 'share_total'), {q: qtyText(q), amt: unsign(tot.s)}));
    }
    if (card.live) lines.push(fill(CL('share_src_live'), {date: card.live_date}));
    else lines.push(CL(card.data_source === 'synthetic' ? 'share_src_demo' : 'share_src_real'));
    lines.push(fill(CL('share_date'), {date: card.as_of || new Date().toISOString().slice(0, 10)}));
    return lines.join('\n');
  }

  // ── Slot-filling tap buttons (crop / quantity / origin mandi) ──────────────
  function renderOptions(opts) {
    const grid = el('div', 'opt-grid');
    (opts.items || []).forEach(it => {
      const b = el('button', 'opt-btn', it.label);
      b.type = 'button';
      b.onclick = () => sendChat({text: it.label});
      grid.appendChild(b);
    });
    if (opts.other) {
      const o = el('button', 'opt-btn other', opts.other.label);
      o.type = 'button';
      o.onclick = () => {
        const input = document.getElementById('chat-input');
        input.placeholder = opts.other.placeholder || L('placeholder');
        input.value = '';
        input.focus();
      };
      grid.appendChild(o);
    }
    return grid;
  }

  // ── Contextual follow-up chips from the server (2-3 per answer) ────────────
  function renderFollowups(list) {
    const wrap = el('div', 'qr-chips');
    list.slice(0, 3).forEach(f => {
      const c = el('button', 'qr-chip', f.label);
      c.type = 'button';
      c.onclick = () => sendChat({text: f.text || f.label});
      wrap.appendChild(c);
    });
    return wrap;
  }

  // ── Greeting: today's real prices strip (cached; hidden if Agmarknet gives nothing) ──
  const stripCache = {};
  function loadLiveStrip(wrap) {
    if (!wrap) return;
    const holder = el('div', 'live-strip');
    holder.appendChild(el('div', 'ls-t', L('strip_loading')));
    wrap.insertBefore(holder, wrap.querySelector('.replay-btn'));
    const lang = chatLang;
    const render = (d) => {
      holder.innerHTML = '';
      if (!d || !d.any) { holder.remove(); return; }
      holder.appendChild(el('div', 'ls-t', L('strip_title')));
      const row = el('div', 'ls-row');
      d.items.filter(i => i.available).forEach(i => {
        const c = el('button', 'ls-chip');
        c.type = 'button';
        c.appendChild(el('b', null, i.icon + ' ' + i.label + ' ' + i.price_inr + '/' + d.unit));
        c.appendChild(el('span', null, i.mandi_label + ' · ' + i.date));
        c.title = i.market;
        c.onclick = () => sendChat({text: i.ask});
        row.appendChild(c);
      });
      holder.appendChild(row);
    };
    if (stripCache[lang]) { render(stripCache[lang]); return; }
    fetch('/api/live_strip?lang=' + encodeURIComponent(lang))
      .then(r => r.json()).then(d => { stripCache[lang] = d; render(d); })
      .catch(() => holder.remove());
  }

  // Quick-reply chips under the latest card (config.py mandis only).
  function renderChips(card) {
    const wrap = el('div', 'qr-chips');
    const add = (label) => {
      const c = el('button', 'qr-chip', label);
      c.type = 'button';
      c.onclick = () => sendChat({text: label});
      wrap.appendChild(c);
    };
    const skip = [card.best && card.best.mandi, card.focus && card.focus.mandi];
    CHAT_SCOPE.sell_mandis.filter(m => skip.indexOf(m) < 0).slice(0, 2)
      .forEach(m => add(fill(L('chip_and_in'), {mandi: localName(m)})));
    add(L('chip_when'));
    add(L('chip_accuracy'));
    return wrap;
  }

  // ── Farmer mode form ───────────────────────────────────────────────────────
  function fillSelect(id, values) {
    const sel = document.getElementById(id);
    const keep = sel.value;
    sel.innerHTML = '';
    values.forEach(v => {
      const o = document.createElement('option');
      o.value = v; o.textContent = localName(v);
      sel.appendChild(o);
    });
    if (keep && values.indexOf(keep) >= 0) sel.value = keep;
  }

  function farmerApplyLang() {
    document.getElementById('chat-farmer-btn').textContent = L('farmer_btn');
    document.getElementById('ff-title').textContent = L('farmer_title');
    document.getElementById('ff-crop-l').textContent = L('form_crop');
    document.getElementById('ff-qty-l').textContent = L('form_qty');
    document.getElementById('ff-origin-l').textContent = L('form_origin');
    document.getElementById('ff-go').textContent = L('form_go');
    document.getElementById('ff-cancel').textContent = L('form_cancel');
    fillSelect('ff-crop', CHAT_SCOPE.crops);
    fillSelect('ff-origin', CHAT_SCOPE.buy_mandis);
  }

  function toggleFarmer(force) {
    const f = document.getElementById('chat-farmer');
    const open = (typeof force === 'boolean') ? force : !f.classList.contains('open');
    f.classList.toggle('open', open);
    document.getElementById('chat-suggestions').style.display = open ? 'none' : '';
    if (open) document.getElementById('ff-crop').focus();
  }

  function submitFarmer(ev) {
    if (ev) ev.preventDefault();
    const crop = document.getElementById('ff-crop').value;
    const origin = document.getElementById('ff-origin').value;
    const qty = parseFloat(document.getElementById('ff-qty').value);
    if (!crop || !origin || !(qty > 0)) { document.getElementById('ff-qty').focus(); return; }
    toggleFarmer(false);
    const text = fill(L('form_query'), {q: qtyText(qty), crop: localName(crop), origin: localName(origin)});
    sendChat({text: text, form: {crop: crop, quantity_qtl: qty, origin_mandi: origin}});
  }

  // ══ Voice (phase 4): mic input + read-aloud. Browser-only; numbers are never changed. ══
  const VOICE_LANG = {en: 'en-IN', hi: 'hi-IN', pa: 'pa-IN'};
  const TTS_KEY = 'agribot_tts';
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition || null;
  const TTS_OK = ('speechSynthesis' in window) && ('SpeechSynthesisUtterance' in window);
  // Built with new RegExp so an old browser without \p{...} support cannot break the whole script.
  let EMOJI_RE = null, WORDY_RE = null;
  try { EMOJI_RE = new RegExp('\\p{Extended_Pictographic}', 'gu'); } catch (e) { /* old browser */ }
  try { WORDY_RE = new RegExp('[\\p{L}\\p{N}]', 'u'); } catch (e) { /* old browser */ }

  // ── Status line under the messages (listening / errors / notes / "use Chrome") ──
  let voiceStatusTimer = null;
  function showVoiceStatus(text, kind, ms) {
    const el = document.getElementById('chat-voice-status');
    clearTimeout(voiceStatusTimer);
    el.className = text ? ('show ' + (kind || '')) : '';
    el.textContent = text || '';
    if (text && ms) voiceStatusTimer = setTimeout(restoreVoiceStatus, ms);
  }
  // Resting state: the one-line "Use Chrome" hint if voice input is unsupported, else nothing.
  function restoreVoiceStatus() {
    showVoiceStatus((SR || REC_OK) ? '' : L('voice_unsupported'), '');
  }

  // Which language is a reply written in? (script-based, falls back to English)
  function detectTextLang(text) {
    const t = String(text || '');
    if (/[\u0A00-\u0A7F]/.test(t)) return 'pa';
    if (/[\u0900-\u097F]/.test(t)) return 'hi';
    return 'en';
  }

  // ── Mic input ───────────────────────────────────────────────────────────────
  // Order (voice_order.js): on-device Web Speech -> Google Web Speech (online only)
  // -> local POST /api/stt (Vosk, works with no internet) -> "please type".
  // Each path is feature-detected: older Chrome has no SpeechRecognition.available().
  const AV = window.AgriVoice || null;
  const SR_LOCAL_API = !!(SR && typeof SR.available === 'function');
  const SR_INSTALL_API = !!(SR && typeof SR.install === 'function');
  const AC = window.AudioContext || window.webkitAudioContext || null;
  const REC_OK = !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia &&
                    window.MediaRecorder && AC && typeof fetch === 'function');
  let recog = null, micOn = false, micSent = false, micBase = '';
  const srLocal = {};          // lang -> {status, tag}: on-device recognition pack state
  const srLocalDown = {};      // lang -> true once on-device recognition failed this session
  let srCloudDownUntil = 0;    // after a 'network' error, skip Google's service for a minute
  let sttLangs = {};           // /api/health voice.stt.langs: lang -> 'ready' | 'unsupported' | ...
  let voiceHealth = null;

  function isOnline() { return navigator.onLine !== false; }

  function micCaps(lang) {
    const lp = srLocal[lang] || {};
    return {
      srLocal: SR_LOCAL_API ? (lp.status || null) : null,
      srLocalDown: !!srLocalDown[lang],
      srCloud: !!SR,
      srCloudDown: Date.now() < srCloudDownUntil,
      online: isOnline(),
      stt: sttLangs[lang] || null,
      recorder: REC_OK,
      canInstall: SR_INSTALL_API,
      voices: (ttsVoices || []).map(v => ({lang: v.lang, localService: v.localService})),
      serverTts: serverTtsOk(),
      lang: lang
    };
  }

  function micPath(lang) {
    if (!AV) return SR ? 'sr-cloud' : 'type';      // voice_order.js failed to load: old behaviour
    return AV.pickMicPath(micCaps(lang));
  }

  // Ask Chrome whether an on-device pack exists for this language (first tag that is not
  // 'unavailable' wins, e.g. en-IN then en-US). Never throws.
  async function checkSrLocal(lang) {
    if (!SR_LOCAL_API || !AV) return;
    let best = {status: 'unavailable', tag: null};
    for (const tag of AV.srCandidates(lang)) {
      let st = 'unavailable';
      try { st = await SR.available({langs: [tag], processLocally: true}); } catch (e) { st = 'unavailable'; }
      if (st === 'available') { best = {status: st, tag: tag}; break; }
      if (best.status === 'unavailable' && st !== 'unavailable') best = {status: st, tag: tag};
    }
    srLocal[lang] = best;
  }

  async function fetchVoiceHealth() {
    const ctl = (typeof AbortController === 'function') ? new AbortController() : null;
    const t = setTimeout(() => { if (ctl) ctl.abort(); }, 5000);
    try {
      const r = await fetch('/api/health', {signal: ctl ? ctl.signal : undefined});
      const info = await r.json();
      voiceHealth = info.voice || null;
      sttLangs = (voiceHealth && voiceHealth.stt && voiceHealth.stt.langs) || {};
    } catch (e) { /* server busy: keep what we had */ }
    clearTimeout(t);
  }

  let voiceCapsGen = 0;
  async function refreshVoiceCaps(skipHealth) {
    const gen = ++voiceCapsGen, lang = chatLang;
    await Promise.all([skipHealth ? null : fetchVoiceHealth(), checkSrLocal(lang)]);
    if (gen === voiceCapsGen) updateVoiceUi();
  }

  // Header indicator, mic button visibility and the voice-pack button for the current language.
  function updateVoiceUi() {
    const lang = chatLang, caps = micCaps(lang);
    const mic = document.getElementById('chat-mic');
    mic.style.display = (SR || REC_OK) ? '' : 'none';
    document.getElementById('chat-hf').style.display = (SR || REC_OK) ? '' : 'none';
    const ind = document.getElementById('chat-voice-ind');
    if (AV) {
      const state = AV.voiceIndicator(caps);
      ind.textContent = L(state === 'online' ? 'voice_ind_online' : state === 'offline-ready' ? 'voice_ind_offline' : 'voice_ind_none');
      ind.dataset.state = state;
      const offMic = AV.pickMicPath(Object.assign({}, caps, {online: false})) !== 'type';
      const offTts = AV.pickTtsPath({online: false, voices: caps.voices, lang: lang}).path !== 'none';
      ind.title = fill(L('voice_ind_title'), {mic: offMic ? '✓ offline' : '✗ offline', tts: offTts ? '✓ offline' : '✗ offline'});
    }
    const vp = document.getElementById('chat-voicepack');
    const offer = !!(AV && AV.offerVoicePack(caps));
    vp.classList.toggle('show', offer);
    if (!vp.disabled) vp.textContent = L('voicepack_btn');
  }

  // "Download offline voice pack": SpeechRecognition.install() must run inside the tap.
  function installVoicePack() {
    const lang = chatLang, lp = srLocal[lang] || {};
    const vp = document.getElementById('chat-voicepack');
    if (!SR_INSTALL_API || !lp.tag) return;
    let pr;
    try { pr = SR.install({langs: [lp.tag], processLocally: true}); }
    catch (e) { showVoiceStatus(L('voicepack_failed'), 'error', 8000); return; }
    vp.disabled = true; vp.textContent = L('voicepack_busy');
    Promise.resolve(pr).then(ok => {
      vp.disabled = false;
      if (ok) { srLocalDown[lang] = false; showVoiceStatus(L('voicepack_done'), '', 8000); }
      else showVoiceStatus(L('voicepack_failed'), 'error', 8000);
      refreshVoiceCaps(true);
    }, () => {
      vp.disabled = false;
      showVoiceStatus(L('voicepack_failed'), 'error', 8000);
      refreshVoiceCaps(true);
    });
  }

  function setMicUi(on, offline) {
    const b = document.getElementById('chat-mic');
    b.classList.toggle('listening', on);
    b.setAttribute('aria-pressed', on ? 'true' : 'false');
    b.title = L(on ? 'mic_stop_title' : 'mic_title');
    b.setAttribute('aria-label', b.title);
    document.getElementById('chat-input').placeholder = on ? L('listening_placeholder') : L('placeholder');
    if (on) showVoiceStatus(L(offline ? 'stt_listening' : 'listening'), 'listening');
  }

  function endMic(r, keepStatus) {
    if (recog !== r) return;          // an older session ending late: ignore
    recog = null; micOn = false;
    setMicUi(false);
    if (!keepStatus) restoreVoiceStatus();
  }

  function toggleMic() { if (micOn) stopMic(false); else startMic(); }

  // A heard question: put it in the box and send it (same for every mic path).
  function micHeard(text) {
    const input = document.getElementById('chat-input');
    input.value = (micBase + text).slice(0, 500);
    updateCharCount();
    micSent = true;
    hfMisses = 0;
    sendChat();
  }

  function micFailed(key, kind) {
    showVoiceStatus(L(key), kind || 'error', 8000);
    if (handsFree) setHandsFree(false);
  }

  function startMic() {
    if (micOn || chatBusy) return;
    stopSpeaking();                    // never listen while the bot is talking
    const input = document.getElementById('chat-input');
    micBase = input.value.trim();
    if (micBase) micBase += ' ';
    micSent = false;
    const path = micPath(chatLang);
    if (path === 'sr-local') return startSr(true);
    if (path === 'sr-cloud') return startSr(false);
    if (path === 'stt') return startStt();
    const why = AV ? AV.typeReason(micCaps(chatLang)) : 'browser';
    micFailed(why === 'lang' ? 'stt_lang_unsupported' : why === 'setup' ? 'stt_setup_needed' : 'voice_type_instead');
  }

  function startSr(local) {
    let r;
    try { r = new SR(); } catch (e) { showVoiceStatus(L('err_voice_generic'), 'error', 8000); return; }
    const lang = chatLang, lp = srLocal[lang] || {};
    r.lang = (local && lp.tag) || VOICE_LANG[lang] || 'en-IN';
    if (local) {
      try { r.processLocally = true; } catch (e) { /* attribute missing: treated as cloud */ }
    }
    r.interimResults = true;
    r.continuous = false;
    r.maxAlternatives = 1;
    const input = document.getElementById('chat-input');
    let gotResult = false;

    r.onresult = (ev) => {
      if (recog !== r) return;
      gotResult = true;
      let fin = '', interim = '';
      for (let i = 0; i < ev.results.length; i++) {
        const t = ev.results[i][0] ? ev.results[i][0].transcript : '';
        if (ev.results[i].isFinal) fin += t; else interim += t;
      }
      input.value = (micBase + fin + interim).slice(0, 500);   // live interim transcript
      updateCharCount();
      if (fin.trim() && !micSent) {    // final result: auto-send once
        endMic(r);
        micHeard(fin);
      }
    };
    r.onerror = (ev) => {
      if (recog !== r) return;
      if (ev.error === 'aborted') { endMic(r); return; }
      // On-device pack missing / not allowed, or Google's service unreachable: remember it and
      // go straight to the next path in the order (no second tap needed).
      const localFail = local && ['service-not-allowed', 'language-not-supported', 'network'].indexOf(ev.error) >= 0;
      const cloudFail = !local && (ev.error === 'network' || ev.error === 'service-not-allowed' && !isOnline());
      if ((localFail || cloudFail) && !gotResult) {
        if (localFail) srLocalDown[lang] = true; else srCloudDownUntil = Date.now() + 60000;
        endMic(r, true);
        updateVoiceUi();
        const next = micPath(lang);
        if (next !== 'type') { setTimeout(startMic, 50); return; }
      }
      const map = {
        'not-allowed': 'err_mic_denied', 'service-not-allowed': 'err_mic_denied',
        'audio-capture': 'err_no_mic', 'no-speech': 'err_no_speech', 'network': 'err_voice_network'
      };
      showVoiceStatus(L(map[ev.error] || 'err_voice_generic'), 'error', 8000);
      endMic(r, true);
      if (handsFree) {
        // Hands-free: try once more after silence, then switch off (also on mic errors).
        if (ev.error === 'no-speech' && ++hfMisses < 2) hfListenSoon(800);
        else setHandsFree(false);
      }
    };
    r.onend = () => endMic(r);

    recog = r; micOn = true;
    setMicUi(true, local);
    try { r.start(); }
    catch (e) { endMic(r, true); showVoiceStatus(L('err_voice_generic'), 'error', 8000); }
  }

  // ── Local speech-to-text: record with MediaRecorder, send 16 kHz WAV to /api/stt ──
  // Stops by itself after ~1.5 s of silence once speech was heard (or 12 s max).
  function startStt() {
    const lang = chatLang;
    const sess = {stopped: false, aborted: false, stream: null, rec: null, ctx: null, timer: null};
    sess.stop = () => { if (sess.rec && sess.rec.state === 'recording') { try { sess.rec.stop(); } catch (e) { /* ignore */ } } };
    sess.abort = () => { sess.aborted = true; sess.stop(); cleanup(); };
    function cleanup() {
      clearInterval(sess.timer);
      if (sess.stream) sess.stream.getTracks().forEach(t => { try { t.stop(); } catch (e) { /* ignore */ } });
      if (sess.ctx) { try { sess.ctx.close(); } catch (e) { /* ignore */ } }
      sess.stream = null; sess.ctx = null;
    }
    recog = sess; micOn = true;
    setMicUi(true, true);
    navigator.mediaDevices.getUserMedia({audio: {channelCount: 1, echoCancellation: true, noiseSuppression: true}})
      .then(stream => {
        if (recog !== sess || sess.aborted) { stream.getTracks().forEach(t => t.stop()); return; }
        sess.stream = stream;
        const chunks = [];
        const rec = new MediaRecorder(stream);
        sess.rec = rec;
        rec.ondataavailable = (e) => { if (e.data && e.data.size) chunks.push(e.data); };
        rec.onstop = () => {
          cleanup();
          if (sess.aborted || recog !== sess) return;
          if (!sess.heard) { endMic(sess, true); showVoiceStatus(L('err_no_speech'), 'error', 8000); hfNoSpeech(); return; }
          endMic(sess, true);
          showVoiceStatus(L('stt_working'), 'listening');
          sendStt(new Blob(chunks, {type: rec.mimeType || 'audio/webm'}), lang);
        };
        // Simple silence detection on the live level.
        try {
          sess.ctx = new AC();
          const src = sess.ctx.createMediaStreamSource(stream), an = sess.ctx.createAnalyser();
          an.fftSize = 1024; src.connect(an);
          const buf = new Float32Array(an.fftSize), t0 = Date.now();
          let lastLoud = 0;
          sess.timer = setInterval(() => {
            an.getFloatTimeDomainData(buf);
            let sum = 0; for (let i = 0; i < buf.length; i++) sum += buf[i] * buf[i];
            const rms = Math.sqrt(sum / buf.length), now = Date.now();
            if (rms > 0.02) { sess.heard = true; lastLoud = now; }
            if ((sess.heard && now - lastLoud > 1500) || (!sess.heard && now - t0 > 6000) || now - t0 > 12000) sess.stop();
          }, 100);
        } catch (e) { sess.heard = true; setTimeout(sess.stop, 6000); }
        rec.start();
      })
      .catch(err => {
        if (recog !== sess) return;
        cleanup();
        endMic(sess, true);
        const n = err && err.name;
        micFailed(n === 'NotAllowedError' || n === 'SecurityError' ? 'err_mic_denied'
                  : n === 'NotFoundError' ? 'err_no_mic' : 'err_voice_generic');
      });
  }

  function hfNoSpeech() {
    if (!handsFree) return;
    if (++hfMisses < 2) hfListenSoon(800); else setHandsFree(false);
  }

  // Recorded blob -> 16 kHz mono 16-bit WAV (the format Vosk wants; no ffmpeg on the server).
  async function toWav16k(blob) {
    const raw = await blob.arrayBuffer();
    const ctx = new AC();
    let audio;
    try { audio = await ctx.decodeAudioData(raw); } finally { try { ctx.close(); } catch (e) { /* ignore */ } }
    const rate = 16000, len = Math.max(1, Math.ceil(audio.duration * rate));
    const OAC = window.OfflineAudioContext || window.webkitOfflineAudioContext;
    const off = new OAC(1, len, rate);
    const src = off.createBufferSource();
    src.buffer = audio; src.connect(off.destination); src.start();
    const pcm = (await off.startRendering()).getChannelData(0);
    const buf = new ArrayBuffer(44 + pcm.length * 2), dv = new DataView(buf);
    const str = (o, s) => { for (let i = 0; i < s.length; i++) dv.setUint8(o + i, s.charCodeAt(i)); };
    str(0, 'RIFF'); dv.setUint32(4, 36 + pcm.length * 2, true); str(8, 'WAVE'); str(12, 'fmt ');
    dv.setUint32(16, 16, true); dv.setUint16(20, 1, true); dv.setUint16(22, 1, true);
    dv.setUint32(24, rate, true); dv.setUint32(28, rate * 2, true); dv.setUint16(32, 2, true);
    dv.setUint16(34, 16, true); str(36, 'data'); dv.setUint32(40, pcm.length * 2, true);
    for (let i = 0; i < pcm.length; i++) {
      const v = Math.max(-1, Math.min(1, pcm[i]));
      dv.setInt16(44 + i * 2, v < 0 ? v * 0x8000 : v * 0x7FFF, true);
    }
    return new Blob([buf], {type: 'audio/wav'});
  }

  async function sendStt(blob, lang) {
    const mic = document.getElementById('chat-mic');
    mic.disabled = true;
    let key = 'stt_failed';
    try {
      const wav = await toWav16k(blob);
      const ctl = (typeof AbortController === 'function') ? new AbortController() : null;
      const t = setTimeout(() => { if (ctl) ctl.abort(); }, 20000);
      const r = await fetch('/api/stt?lang=' + encodeURIComponent(lang), {
        method: 'POST', headers: {'Content-Type': 'audio/wav'}, body: wav, signal: ctl ? ctl.signal : undefined
      });
      clearTimeout(t);
      const data = await r.json().catch(() => ({}));
      if (r.ok && data.text) {
        mic.disabled = false;
        restoreVoiceStatus();
        if (lang === chatLang) micHeard(data.text);
        return;
      }
      if (r.ok) key = 'err_no_speech';
      else if (data.error === 'unsupported') key = 'stt_lang_unsupported';
      else if (['not_installed', 'no_model', 'disabled'].indexOf(data.error) >= 0) { key = 'stt_setup_needed'; sttLangs[lang] = data.error; updateVoiceUi(); }
    } catch (e) { key = 'stt_failed'; }
    mic.disabled = false;
    showVoiceStatus(L(key), 'error', 8000);
    if (key === 'err_no_speech') hfNoSpeech(); else if (handsFree) setHandsFree(false);
  }

  // abort=true drops what was heard (panel closed, language changed, typed send);
  // abort=false (tap mic again) lets the recognizer deliver the final result, which auto-sends.
  function stopMic(abort) {
    const r = recog;
    if (!r) return;
    try { if (abort) r.abort(); else r.stop(); } catch (e) { /* already stopped */ }
    if (abort) endMic(r);
  }

  // ── Read-aloud (speechSynthesis) ───────────────────────────────────────────
  let ttsOn = true;
  try { if (localStorage.getItem(TTS_KEY) === '0') ttsOn = false; } catch (e) { /* keep default */ }
  let ttsVoices = [];
  let paNoteShown = false;
  const noVoiceNoteShown = {};
  let speakGen = 0, speakQueue = [], currentUtt = null, speakingBtn = null;

  function loadVoices() {
    try { ttsVoices = window.speechSynthesis.getVoices() || []; } catch (e) { ttsVoices = []; }
  }

  // Best voice for a BCP-47 code: language match first, then Google / enhanced / online voices.
  // localOnly: only voices installed on this device (localService === true), which work offline.
  function findVoice(code, localOnly) {
    if (!ttsVoices.length) loadVoices();
    const want = code.toLowerCase(), base = want.split('-')[0];
    let best = null, bestScore = 0;
    ttsVoices.forEach(v => {
      if (localOnly && v.localService !== true) return;
      const l = String(v.lang || '').replace('_', '-').toLowerCase();
      let sc = (l === want) ? 4 : (l.split('-')[0] === base ? 2 : 0);
      if (!sc) return;
      const name = v.name || '';
      // Neural "Natural" voices (Microsoft Edge browser) sound most human; Chrome's online
      // "Google ..." voices are next; both beat the small built-in Mac voices.
      if (/natural|neural/i.test(name)) sc += 4;
      else if (/google/i.test(name)) sc += 3;
      else if (/enhanced|premium|online/i.test(name)) sc += 2;
      if (v.localService === false) sc += 1;
      if (sc > bestScore) { best = v; bestScore = sc; }
    });
    return best;
  }

  // Browser voice when the server voice is not used (offline, or /api/tts failed):
  // a voice installed on this device first (works with no internet); for Punjabi with no
  // local Punjabi voice, a local Hindi voice (Gurmukhi -> Devanagari, one-time note);
  // a network voice only while online; else none (one-time note, reply stays on screen).
  function voiceFor(lang) {
    const code = VOICE_LANG[lang] || 'en-IN';
    const pa = lang === 'pa';
    let v = findVoice(code, true);
    if (v) return {voice: v, lang: code, translit: false, fallback: false};
    if (pa && (v = findVoice('hi-IN', true))) return {voice: v, lang: 'hi-IN', translit: true, fallback: true};
    if (isOnline()) {
      if ((v = findVoice(code))) return {voice: v, lang: code, translit: false, fallback: false};
      if (pa && (v = findVoice('hi-IN'))) return {voice: v, lang: 'hi-IN', translit: true, fallback: true};
    }
    return {voice: null, lang: code, translit: false, fallback: false, none: true};
  }

  // Gurmukhi -> Devanagari (parallel Unicode blocks, U+0A00 -> U+0900), so a Hindi voice
  // can read Punjabi. Digits 0-9 used in replies are ASCII and pass through unchanged.
  function gurmukhiToDevanagari(s) {
    let out = '';
    for (let i = 0; i < s.length; i++) {
      const c = s.charCodeAt(i);
      if (c < 0x0A00 || c > 0x0A7F) { out += s[i]; continue; }
      if (c === 0x0A70) { out += '\u0902'; continue; }               // tippi -> anusvara
      if (c === 0x0A71) {                                             // addak -> double next consonant
        const n = s.charCodeAt(i + 1);
        if (n >= 0x0A15 && n <= 0x0A39) out += String.fromCharCode(n - 0x100) + '\u094D';
        continue;
      }
      if (c === 0x0A72) { out += '\u0907'; continue; }               // iri base
      if (c === 0x0A73) { out += '\u0909'; continue; }               // ura base
      if (c >= 0x0A74) continue;                                      // ek onkar, yakash
      out += String.fromCharCode(c - 0x100);
    }
    return out.replace(/\u0938\u093C/g, '\u0936');   // s + nukta -> sha
  }

  // Text in the reply's own language (not the picker's), for spoken words like "rupees".
  function LL(lang, key) {
    const t = CHAT_I18N[lang] || {};
    return (t[key] !== undefined) ? t[key] : L(key);
  }

  // Make a reply easy to hear: strip markdown, links and emoji; say money as words
  // ("₹1,23,456.50" -> "123456 rupees 50 paise", same value); drop digit-grouping commas;
  // brackets become pauses; expand unit abbreviations. No number is ever changed.
  function cleanForSpeech(text, lang) {
    const lg = lang || chatLang;
    let t = String(text || '');
    t = t.replace(/https?:\/\/\S+/g, ' ');
    t = t.replace(/\*\*|__|`+/g, '');
    t = t.replace(/^\s*#+\s*/gm, '');
    t = t.replace(/^\s*[-*•]\s+/gm, '');
    t = t.replace(/[*_~|>#]/g, ' ');
    if (EMOJI_RE) t = t.replace(EMOJI_RE, '');
    t = t.replace(/[\uFE0F\u200D\u20E3]/g, '');
    t = t.replace(/(^|[\s(:=])[-\u2212](?=\s?(?:\u20B9|Rs))/g, '$1' + LL(lg, 'tts_minus') + ' ');
    t = t.replace(/(?:\u20B9|\bRs\.?)\s?(\d[\d,]*)(?:\.(\d{1,2}))?/g, (m, whole, dec) => {
      let s = whole.replace(/,/g, '') + ' ' + LL(lg, 'tts_rupee');
      if (dec) {
        const paise = parseInt((dec + '0').slice(0, 2), 10);
        if (paise) s += ' ' + paise + ' ' + LL(lg, 'tts_paise');
      }
      return s;
    });
    t = t.replace(/(\d),(?=\d{2,3}\b)/g, '$1');
    t = t.replace(/[()[\]{}]/g, ', ');
    (L('tts_replace') || []).forEach(pair => { t = t.split(pair[0]).join(pair[1]); });
    t = t.replace(/[ \t]+/g, ' ').replace(/ ,/g, ',').replace(/,(\s*,)+/g, ',').replace(/,\s*([.!?:;\u0964])/g, '$1').replace(/^[\s,]+|[\s,]+$/g, '');
    return t;
  }

  // Sentence-sized chunks (Chrome cuts off long utterances). A full stop only ends a
  // sentence when followed by a space/end, so 1,23,456.50 is never split.
  // The server voice takes whole sentences (up to ~400 chars), so it never restarts mid-sentence;
  // the browser voice needs <= 160 (Chrome cuts off long utterances).
  function splitChunks(t, maxLen) {
    const MAX = maxLen || 160, out = [];
    const push = (seg) => {
      seg = seg.trim();
      if (!seg || !(WORDY_RE ? WORDY_RE.test(seg) : /\w/.test(seg) || /[^\x00-\x7F]/.test(seg))) return;
      if (seg.length <= MAX) { out.push(seg); return; }
      let cur = '';
      seg.split(' ').forEach(w => {
        if (cur && (cur.length + w.length + 1 > MAX || (cur.length > 90 && /[,;:]$/.test(cur)))) {
          out.push(cur); cur = '';
        }
        cur = cur ? cur + ' ' + w : w;
      });
      if (cur) out.push(cur);
    };
    let cur = '';
    for (let i = 0; i < t.length; i++) {
      const ch = t[i];
      if (ch === '\n') { push(cur); cur = ''; continue; }
      cur += ch;
      if ('.!?\u0964\u0965'.indexOf(ch) >= 0 && (i + 1 >= t.length || /\s/.test(t[i + 1]))) { push(cur); cur = ''; }
    }
    push(cur);
    return out;
  }

  function resetSpeakingBtn() {
    if (speakingBtn) {
      speakingBtn.classList.remove('speaking');
      speakingBtn.title = L('replay_title');
      speakingBtn = null;
    }
  }

  function stopSpeaking() {
    hfListenAfterSpeak = false;
    speakGen++;
    if (currentAudio) {
      try { currentAudio.pause(); currentAudio.removeAttribute('src'); } catch (e) { /* ignore */ }
      currentAudio = null;
    }
    speakQueue.forEach(it => {
      try { if (it.ctl) it.ctl.abort(); } catch (e) { /* ignore */ }
      if (it.url) { try { URL.revokeObjectURL(it.url); } catch (e) { /* ignore */ } }
    });
    speakQueue = [];
    currentUtt = null;
    resetSpeakingBtn();
    if (TTS_OK) { try { window.speechSynthesis.cancel(); } catch (e) { /* ignore */ } }
  }

  // ── Server voice (POST /api/tts, tts_server.py): clear Hindi / Punjabi / Indian English.
  // Used first; on any failure the browser's own speechSynthesis voice takes over.
  // localStorage agribot_tts_engine = 'browser' forces the browser voice (for comparison).
  const TTS_ENGINE_KEY = 'agribot_tts_engine';
  let serverTtsDownUntil = 0, currentAudio = null;
  function serverTtsOk() {
    try { if (localStorage.getItem(TTS_ENGINE_KEY) === 'browser') return false; } catch (e) { /* ignore */ }
    return Date.now() > serverTtsDownUntil && typeof fetch === 'function' && typeof Audio === 'function';
  }
  function serverTtsFailed() { serverTtsDownUntil = Date.now() + 120000; }   // retry after 2 min
  function fetchTts(item, lang) {
    if (item.p) return item.p;
    const ctl = (typeof AbortController === 'function') ? new AbortController() : null;
    item.ctl = ctl;
    const timer = setTimeout(() => { if (ctl) ctl.abort(); }, 12000);   // edge-tts can take 5-7 s per sentence
    item.p = fetch('/api/tts', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({text: item.text, lang: lang}), signal: ctl ? ctl.signal : undefined
    }).then(r => {
      clearTimeout(timer);
      if (!r.ok) throw new Error('tts ' + r.status);
      return r.blob();
    }).then(b => {
      item.url = URL.createObjectURL(b);
      return item.url;
    }, err => { clearTimeout(timer); throw err; });
    item.p.catch(() => { /* handled where it is played */ });
    return item.p;
  }

  function speakText(text, lang, btn) {
    const useServer = serverTtsOk() && isOnline();   // the server voice needs internet
    if (!TTS_OK && !useServer) return false;
    stopSpeaking();
    lang = lang || chatLang;
    const chunks = splitChunks(cleanForSpeech(text, lang), useServer ? 400 : 160);
    if (!chunks.length) return false;
    const gen = speakGen;
    if (btn) { speakingBtn = btn; btn.classList.add('speaking'); btn.title = L('stop_speaking_title'); }
    speakQueue = chunks.map(c => ({text: c}));
    const ctx = {lang: lang, server: useServer, info: TTS_OK ? voiceFor(lang) : null};
    if (useServer) {                              // start downloading the first two chunks now
      fetchTts(speakQueue[0], lang);
      if (speakQueue[1]) fetchTts(speakQueue[1], lang);
    }
    // Chrome can drop an utterance queued right after cancel(), so start on a later tick.
    setTimeout(() => speakNext(gen, ctx), useServer ? 0 : 80);
    return true;
  }

  function speakNext(gen, ctx) {
    if (gen !== speakGen) return;                 // cancelled meanwhile
    const item = speakQueue.shift();
    if (item === undefined) { currentUtt = null; resetSpeakingBtn(); onSpeechDone(); return; }
    const next = () => speakNext(gen, ctx);
    if (ctx.server && serverTtsOk()) {
      if (speakQueue[0]) fetchTts(speakQueue[0], ctx.lang);   // prefetch the next chunk
      fetchTts(item, ctx.lang).then(url => {
        if (gen !== speakGen) return;
        const a = new Audio(url);
        currentAudio = a;
        let done = false;
        const finish = (ok) => {
          if (done) return; done = true;
          try { URL.revokeObjectURL(url); } catch (e) { /* ignore */ }
          if (currentAudio === a) currentAudio = null;
          if (gen !== speakGen) return;
          if (ok) next(); else speakBrowserChunk(item.text, gen, ctx, next);
        };
        a.onended = () => finish(true);
        a.onerror = () => { serverTtsFailed(); ctx.server = false; finish(false); };
        const pr = a.play();
        // Autoplay blocked (no tap yet): use the browser voice for this chunk.
        if (pr && pr.catch) pr.catch(() => finish(false));
      }).catch(() => {
        if (gen !== speakGen) return;
        serverTtsFailed(); ctx.server = false;
        speakBrowserChunk(item.text, gen, ctx, next);
      });
      return;
    }
    speakBrowserChunk(item.text, gen, ctx, next);
  }

  function speakBrowserChunk(text, gen, ctx, next) {
    if (gen !== speakGen) return;
    if (!TTS_OK) { next(); return; }
    if (text.length > 170) {                      // a long server-sized chunk: re-split for the browser
      const parts = splitChunks(text, 160);
      if (parts.length > 1) { text = parts[0]; speakQueue.unshift(...parts.slice(1).map(p => ({text: p}))); ctx.server = false; }
    }
    const info = ctx.info || (ctx.info = voiceFor(ctx.lang));
    if (info.none) {                              // no usable voice: say so once, skip reading
      if (!noVoiceNoteShown[ctx.lang]) { noVoiceNoteShown[ctx.lang] = true; showVoiceStatus(L('voice_no_local'), '', 9000); }
      speakQueue = []; next(); return;
    }
    if (info.fallback && !paNoteShown) {
      paNoteShown = true;
      showVoiceStatus(L('pa_voice_note'), '', 9000);
    }
    const u = new SpeechSynthesisUtterance(info.translit ? gurmukhiToDevanagari(text) : text);
    u.lang = info.lang;
    if (info.voice) u.voice = info.voice;
    u.rate = info.lang.indexOf('en') === 0 ? 0.95 : 0.9;   // a little slower for Hindi/Punjabi
    u.pitch = 1;
    u.onend = next;
    u.onerror = next;                             // skip a failed chunk; cancel() bumps gen
    currentUtt = u;                               // keep a reference so Chrome fires onend
    try {
      if (window.speechSynthesis.paused) window.speechSynthesis.resume();
      window.speechSynthesis.speak(u);
    } catch (e) { stopSpeaking(); }
  }

  // Auto read-aloud of a new bot message (only when the 🔊 toggle is on).
  function readAloud(wrap) {
    if (!ttsOn || (!TTS_OK && !(serverTtsOk() && isOnline())) || !wrap || !chatOpen) return false;
    return speakText(wrap._speakText, wrap._speakLang, wrap.querySelector('.replay-btn'));
  }

  // ── Hands-free: listen again after the bot has finished speaking ──────────
  let handsFree = false, hfListenAfterSpeak = false, hfMisses = 0;
  function updateHfUi() {
    const b = document.getElementById('chat-hf');
    b.classList.toggle('on', handsFree);
    b.setAttribute('aria-pressed', handsFree ? 'true' : 'false');
    b.title = L(handsFree ? 'hf_on_title' : 'hf_off_title');
    b.setAttribute('aria-label', b.title);
  }
  function setHandsFree(on) {
    handsFree = !!(on && (SR || REC_OK));
    hfMisses = 0;
    hfListenAfterSpeak = false;
    updateHfUi();
    showVoiceStatus(L(handsFree ? 'hf_on_status' : 'hf_off_status'), '', 4000);
  }
  function toggleHandsFree() {
    setHandsFree(!handsFree);
    if (handsFree && chatOpen && !chatBusy) { stopSpeaking(); setTimeout(startMic, 250); }
    if (!handsFree && micOn) stopMic(true);
  }
  function hfListenSoon(ms) {
    setTimeout(() => { if (handsFree && chatOpen && !chatBusy && !micOn) startMic(); }, ms || 400);
  }
  // Called after every bot reply: spoke = read-aloud started for it.
  function hfAfterReply(spoke) {
    if (!handsFree) return;
    if (spoke) hfListenAfterSpeak = true;   // wait for speech to finish (onSpeechDone)
    else hfListenSoon(600);
  }
  function onSpeechDone() {
    if (hfListenAfterSpeak) { hfListenAfterSpeak = false; hfListenSoon(400); }
  }

  function updateTtsUi() {
    const b = document.getElementById('chat-tts');
    b.textContent = ttsOn ? '🔊' : '🔇';
    b.classList.toggle('off', !ttsOn);
    b.setAttribute('aria-pressed', ttsOn ? 'true' : 'false');
    b.title = L(ttsOn ? 'tts_on_title' : 'tts_off_title');
    b.setAttribute('aria-label', b.title);
  }

  function toggleTts() {
    ttsOn = !ttsOn;
    try { localStorage.setItem(TTS_KEY, ttsOn ? '1' : '0'); } catch (e) { /* private mode */ }
    if (!ttsOn) stopSpeaking();
    updateTtsUi();
  }

  // Called from applyChatLang(): relabel voice controls in the new language.
  function voiceApplyLang() {
    if (micOn) stopMic(true);          // recognition language is fixed per session
    stopSpeaking();
    setMicUi(false);
    restoreVoiceStatus();
    updateTtsUi();
    updateHfUi();
    updateVoiceUi();
    refreshVoiceCaps(true);            // on-device pack state for the new language
    document.querySelectorAll('#chat-messages .replay-btn').forEach(b => {
      b.title = L('replay_title'); b.setAttribute('aria-label', b.title);
    });
  }

  function initVoice() {
    if (SR || REC_OK) { document.getElementById('chat-mic').style.display = ''; document.getElementById('chat-hf').style.display = ''; }
    if (!TTS_OK && typeof Audio !== 'function') document.getElementById('chat-panel').classList.add('no-tts');
    if (TTS_OK) {
      loadVoices();
      try { window.speechSynthesis.onvoiceschanged = () => { loadVoices(); updateVoiceUi(); }; } catch (e) { /* ignore */ }
    }
    // Wi-Fi on/off: re-check the server voice and the indicator.
    window.addEventListener('online', () => { serverTtsDownUntil = 0; refreshVoiceCaps(); });
    window.addEventListener('offline', () => { updateVoiceUi(); refreshVoiceCaps(); });
    refreshVoiceCaps();
    // Chrome keeps talking across a reload; stop speech and mic when the page goes away.
    window.addEventListener('pagehide', () => { stopSpeaking(); stopMic(true); });
  }

  initVoice();
  applyChatLang();

  // ── Auto-refresh: skip if chat is open (preserves conversation) ─────────────
  const _origCountdown = 60;
  let _cd = _origCountdown;
  const _timer = setInterval(() => {
    _cd--;
    const el = document.getElementById('refresh-timer');
    if (el) el.textContent = `Auto-refresh in ${_cd}s`;
    if (_cd <= 0) {
      if (!chatOpen) {
        location.reload();
      } else {
        // Chat is open: silently reload data in background, don't disrupt chat
        _cd = _origCountdown;
        loadAll();   // defined in the main script above
      }
    }
  }, 1000);
  </script>
</body>
</html>"""


class DashboardHandler(BaseHTTPRequestHandler):
    def send_json(self, value, status=200):
        body = json.dumps(value, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_HEAD(self):
        parsed = urlparse(self.path)
        path = unquote(parsed.path)

        if path == "/":
            body = page_html().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            return

        if path.startswith("/results/"):
            name = Path(path[len("/results/"):]).name
            file_path = RESULTS_DIR / name
            if file_path.is_file():
                ct = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
                self.send_response(200)
                self.send_header("Content-Type", ct)
                self.send_header("Content-Length", str(file_path.stat().st_size))
                self.end_headers()
                return

        self.send_error(404)

    def do_GET(self):
        parsed = urlparse(self.path)
        path   = unquote(parsed.path)

        if path == "/":
            body = page_html().encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if path.startswith("/api/csv/"):
            name = Path(path[len("/api/csv/"):]).name
            self.send_json(read_csv(name))
            return

        if path == "/chat_i18n.js":
            # Chat UI strings (en/hi/pa) from lang_data.py; the page falls back to English if this fails.
            try:
                from lang_data import LOCAL_NAMES, UI_STRINGS
                js = "window.AGRIBOT_I18N = " + json.dumps(UI_STRINGS, ensure_ascii=False) + ";\n"
                try:  # supported crops/mandis (config.py only) for the farmer-mode dropdowns
                    from chat_scope import SUPPORTED_BUY_MANDIS, SUPPORTED_CROPS, SUPPORTED_SELL_MANDIS
                    scope = {"crops": SUPPORTED_CROPS, "buy_mandis": SUPPORTED_BUY_MANDIS,
                             "sell_mandis": SUPPORTED_SELL_MANDIS, "names": LOCAL_NAMES}
                    js += "window.AGRIBOT_SCOPE = " + json.dumps(scope, ensure_ascii=False) + ";\n"
                except Exception as e:
                    logging.error(f"/chat_i18n.js scope error: {e}")
                try:  # sourced per-crop spoilage (crop_costs.py) for the Profit Calculator panel
                    from crop_costs import CROP_COSTS
                    spoil = {c: round((v["transit_loss_pct"] + v["market_loss_pct"]) / 100, 4) for c, v in CROP_COSTS.items()}
                    js += ("try { const S = " + json.dumps(spoil) + "; for (const c in S) "
                           "{ if (typeof CROP_PARAMS !== 'undefined' && CROP_PARAMS[c]) CROP_PARAMS[c].shrink = S[c]; } } "
                           "catch (e) {}\n")
                except Exception as e:
                    logging.error(f"/chat_i18n.js crop cost error: {e}")
            except Exception as e:
                logging.error(f"/chat_i18n.js error: {e}")
                js = "/* chat strings unavailable */\n"
            body = js.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/javascript; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if path == "/voice_order.js":
            # Mic / read-aloud fallback order for the chat (pure JS, tested with node).
            try:
                body = (Path(__file__).resolve().parent / "voice_order.js").read_bytes()
            except Exception as e:
                logging.error(f"/voice_order.js error: {e}")
                body = b"/* voice order unavailable: the chat uses its built-in defaults */\n"
            self.send_response(200)
            self.send_header("Content-Type", "application/javascript; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if path == "/api/live_strip":
            # Greeting strip: one real Agmarknet price per crop (live_strip.py, cached, time-boxed)
            lang = (parse_qs(parsed.query).get("lang") or ["en"])[0]
            try:
                from live_strip import get_strip
                self.send_json(get_strip(lang))
            except Exception as e:
                logging.error(f"/api/live_strip error: {e}")
                self.send_json({"any": False, "items": []})
            return

        if path == "/api/health":
            try:
                from llm_provider import health
                info = health()
            except Exception as e:
                logging.error(f"/api/health error: {e}")
                info = {"status": "degraded", "error": str(e),
                        "configured_providers": ["offline"], "active_provider": "offline"}
            info["chat_enabled"] = CHAT_ENABLED
            try:  # voice: online / offline-ready / not available (stt_server.py)
                from stt_server import voice_health
                info["voice"] = voice_health()
            except Exception as e:
                logging.error(f"/api/health voice error: {e}")
                info["voice"] = {"status": "not available", "error": str(e)}
            self.send_json(info)
            return

        if path == "/api/files":
            files = sorted(item.name for item in RESULTS_DIR.iterdir() if item.is_file()) \
                    if RESULTS_DIR.exists() else []
            self.send_json(files)
            return

        if path == "/api/summary":
            text = ""
            sp = RESULTS_DIR / "progress_summary.txt"
            if sp.exists():
                text = sp.read_text(encoding="utf-8")
            backtest   = read_csv("table_arbitrage_backtest.csv")
            all_row    = next((r for r in backtest if (r.get("crop") or r.get("") or "").strip() == "ALL"), {})

            def clean_metric(val):
                if val is None:
                    return ""
                s = str(val).strip()
                if s.lower() in ("nan", "null", "none"):
                    return ""
                return s

            avg_profit = clean_metric(all_row.get("profit_ai", ""))
            pick_acc   = clean_metric(all_row.get("pick_accuracy_%", "")).rstrip("%")

            # Fallback to progress_summary.txt if CSV didn't yield values
            if not avg_profit and text:
                import re
                m = re.search(r"AI strategy avg profit Rs\s*([0-9.]+)", text)
                if m:
                    avg_profit = m.group(1)
            if not pick_acc and text:
                import re
                m = re.search(r"Pick accuracy.*?:\s*([0-9.]+)", text)
                if m:
                    pick_acc = m.group(1)

            comparison = read_csv("table_model_comparison.csv")
            tuned      = [r for r in comparison if r.get("stage") == "tuned"]
            best       = min(tuned, key=lambda r: float(r.get("RMSE", "9999"))) if tuned else {}

            # Data source & Last updated
            data_source = "synthetic"
            last_updated = ""
            if text:
                import re
                m_src = re.search(r"Data source\s*:\s*([a-zA-Z]+)", text)
                if m_src:
                    data_source = m_src.group(1).strip().lower()
                m_upd = re.search(r"Last updated\s*:\s*(.+)", text)
                if m_upd:
                    last_updated = m_upd.group(1).strip()

            if not last_updated and sp.exists():
                from datetime import datetime
                last_updated = datetime.fromtimestamp(sp.stat().st_mtime).strftime("%Y-%m-%d %H:%M")

            # Count pairs
            all_results = read_csv("model_results_all.csv")
            pairs = len(set(r.get("key", "") for r in all_results if r.get("stage") == "tuned"))
            # Row count from processed real/fallback dataset first, then legacy CSV
            dataset = DATA_DIR / "processed" / "prices_all.csv"
            if not dataset.exists():
                dataset = DATA_DIR / "mandi_prices.csv"
            total_rows = ""
            if dataset.exists():
                try:
                    with dataset.open(encoding="utf-8") as f:
                        total_rows = f"{max(0, sum(1 for _ in f) - 1):,}"
                except Exception:
                    pass
            self.send_json({
                "text":          text,
                "data_source":   data_source,
                "last_updated":  last_updated,
                "best_rmse":     clean_metric(best.get("RMSE", "")),
                "best_mape":     clean_metric(best.get("MAPE", "")),
                "avg_profit":    avg_profit,
                "pick_accuracy": pick_acc,
                "pairs":         str(pairs) if pairs else "",
                "total_rows":    total_rows,
            })
            return

        if path.startswith("/results/"):
            name      = Path(path[len("/results/"):]).name
            file_path = RESULTS_DIR / name
            if not file_path.is_file():
                self.send_error(404)
                return
            body = file_path.read_bytes()
            ct   = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
            self.send_response(200)
            self.send_header("Content-Type", ct)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        self.send_error(404)

    def do_POST(self):
        parsed = urlparse(self.path)
        path   = unquote(parsed.path)

        if path == "/api/stt":
            # Offline speech-to-text (stt_server.py, Vosk): body = 16 kHz mono 16-bit WAV from the
            # browser, ?lang=en|hi|pa. Errors carry a code the chat turns into a localized message.
            try:
                import stt_server
                lang = (parse_qs(parsed.query).get("lang") or ["en"])[0].strip().lower()
                length = int(self.headers.get("Content-Length", 0) or 0)
                if length > stt_server.MAX_BYTES:
                    self.send_json({"error": "too_long"}, status=413)
                    return
                data = self.rfile.read(length) if length > 0 else b""
                client_ip = self.headers.get("X-Forwarded-For", self.client_address[0])
                if not stt_server.allow(client_ip):
                    self.send_json({"error": "rate_limited"}, status=429)
                    return
                self.send_json(stt_server.transcribe(data, lang))
            except Exception as e:
                code, status = getattr(e, "code", None), getattr(e, "status", None)
                if not (isinstance(code, str) and isinstance(status, int)):
                    logging.error(f"/api/stt error: {e}")
                    code, status = "stt_failed", 500
                self.send_json({"error": code}, status=status)
            return

        if path == "/api/tts":
            # Clear server-side voice for read-aloud (tts_server.py). Any failure -> 503 and the
            # browser falls back to its own speechSynthesis voice.
            try:
                length = min(int(self.headers.get("Content-Length", 0)), 8192)
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                text = str(body.get("text", ""))[:600]
                lang = str(body.get("lang") or "en").strip().lower()
                if lang not in ("en", "hi", "pa"):
                    lang = "en"
                import tts_server
                client_ip = self.headers.get("X-Forwarded-For", self.client_address[0])
                audio, engine = (tts_server.synthesize_with_engine(text, lang)
                                 if tts_server.allow(client_ip) else (None, None))
            except Exception as e:
                logging.error(f"/api/tts error: {e}")
                audio, engine = None, None
            if not audio:
                self.send_json({"error": "tts unavailable"}, status=503)
                return
            self.send_response(200)
            self.send_header("Content-Type", "audio/mpeg")
            self.send_header("Content-Length", str(len(audio)))
            self.send_header("X-TTS-Engine", str(engine))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(audio)
            return

        if path == "/api/chat":
            # Read body
            try:
                length = int(self.headers.get("Content-Length", 0))
                raw    = self.rfile.read(length)
                body   = json.loads(raw.decode("utf-8"))
            except Exception:
                self.send_json({"reply": "Invalid request body.", "tools_used": []}, status=400)
                return

            message = str(body.get("message", "")).strip()[:500]
            history = body.get("history", [])
            if not isinstance(history, list):
                history = []
            lang = str(body.get("lang") or "en").strip().lower()
            if lang not in ("en", "hi", "pa"):
                lang = "en"

            # Farmer-mode form (optional): {"crop", "quantity_qtl", "origin_mandi"}
            form = body.get("form")
            extra = {"form": form} if isinstance(form, dict) else {}
            # Open slot question from the previous reply (optional), validated in chat_flow.py
            pending = body.get("pending")
            if isinstance(pending, dict) and not extra:
                extra["pending"] = pending

            # Get caller IP for rate limiting
            client_ip = self.headers.get("X-Forwarded-For", self.client_address[0])

            try:
                result = run_chat(message, history, client_ip, lang=lang, **extra)
            except Exception as e:
                logging.error(f"/api/chat error: {e}")
                result = {"reply": "Sorry, something went wrong. Please try again.", "tools_used": []}
            result.setdefault("provider", "none")
            logging.info(f"/api/chat answered by provider={result.get('provider')} lang={lang} "
                         f"tools={result.get('tools_used')}")

            self.send_json(result)
            return

        self.send_error(405, "Method Not Allowed")

    def log_message(self, fmt, *args):
        return


if __name__ == "__main__":
    port = 8000
    server = ThreadingHTTPServer(("0.0.0.0", port), DashboardHandler)
    print(f"🌾 AgriArbitrage Dashboard v2.0 → http://localhost:{port}")
    server.serve_forever()
