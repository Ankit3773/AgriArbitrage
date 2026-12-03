# 🌾 AgriArbitrage – AI-Based Crop Price Prediction & Profit Optimization

### An AI-Based Multi-Model Architecture for Real-Time, Parameter-Optimized Crop Arbitrage and Post-Harvest Economics

AgriArbitrage is an AI-powered agricultural decision-support system designed to help farmers and agricultural traders identify profitable crop-selling opportunities across different mandis.

The system combines machine learning-based price forecasting, hyperparameter optimization, weather-related features, and cost analysis to recommend the most profitable mandi after considering transportation, storage, and spoilage expenses.

---

## 🎯 Problem Statement

Farmers often face difficulties in selecting the right mandi to sell their agricultural produce because of fluctuating market prices, transportation costs, storage expenses, and post-harvest losses.

AgriArbitrage addresses this problem by predicting future mandi prices and calculating potential profits to support better agricultural marketing decisions.

## 🚀 Key Objectives

- Predict future agricultural mandi prices using machine learning.
- Compare multiple regression models for price forecasting.
- Optimize model parameters using GridSearchCV.
- Analyze historical prices, seasonal patterns, and weather features.
- Calculate net profit after transportation, storage, and spoilage costs.
- Identify the most profitable mandi for selling agricultural produce.

## 🧠 Machine Learning Models

The project implements and compares three machine learning regression models:

| Model | Purpose |
|---|---|
| Ridge Regression | Establishes a regularized linear prediction baseline. |
| Random Forest Regressor | Captures nonlinear patterns and relationships in market data. |
| Gradient Boosting Regressor | Improves predictions by learning from previous model errors. |

### Hyperparameter Optimization

GridSearchCV with TimeSeriesSplit is used to optimize model parameters while respecting the chronological order of time-series data.

Model performance is evaluated before and after tuning.

## ⚙️ Project Workflow

1. **Data Collection:** Uses synthetic mandi price and weather data, with support for real CSV data.
2. **Feature Engineering:** Creates lag features, rolling averages, seasonal features, and weather-related variables.
3. **Price Prediction:** Trains Ridge Regression, Random Forest, and Gradient Boosting models.
4. **Model Optimization:** Applies GridSearchCV and TimeSeriesSplit for parameter tuning.
5. **Arbitrage Analysis:** Calculates potential profit after transportation, storage, and spoilage costs to identify the best mandi.

## 🛠️ Technology Stack

- **Programming Language:** Python
- **Data Processing:** Pandas, NumPy
- **Machine Learning:** Scikit-learn
- **Data Visualization:** Matplotlib
- **Model Optimization:** GridSearchCV, TimeSeriesSplit
- **Development Environment:** Visual Studio Code
- **Dashboard:** Python-based dashboard

## 📊 Project Visualizations

The system generates visualizations to analyze prediction accuracy, model optimization, and agricultural arbitrage profitability.

### 1. Actual vs Predicted Prices

Compares actual mandi prices with machine learning model predictions.

### 2. Model Tuning – Before vs After

Demonstrates the impact of hyperparameter optimization on model performance.

### 3. Arbitrage Profit Analysis

Visualizes estimated profit opportunities after considering operational costs.

## 📁 Project Structure

```text
AgriArbitrage/
│
├── config.py                   # Crops, Punjab/sell mandis, OSRM/lookup distances, cost params
├── data_loader.py              # data.gov.in Agmarknet API loader + synthetic fallback
├── weather.py                  # Module 6: Weather Integration (Open-Meteo + importance)
├── price_prediction.py         # Module 1: Crop Price Prediction (1, 3, 7 days ahead)
├── mandi_comparison.py         # Module 2: Multi-Mandi Comparison
├── mandi_recommendation.py     # Module 3: Best Mandi Recommendation & backtest
├── best_time_to_sell.py        # Module 4: Best Time to Sell (days 1-7)
├── profit_calculator.py        # Module 5: Net Profit Calculation (shared formula)
├── main.py                     # End-to-end pipeline (--refresh flag supported)
├── dashboard.py                # Local web dashboard + AgriBot API (localhost:8000)
├── chat_engine.py              # Groq tool-calling assistant (AgriBot)
├── data/
│   ├── raw/                    # Raw Agmarknet JSON/CSV + weather/ cache
│   └── processed/              # Cleaned growing daily price history
├── results/                    # Output CSVs, graphs (.png), progress_summary.txt
├── .env.example                # API key template (DATA_GOV_API_KEY, GROQ_API_KEY)
├── requirements.txt
└── README.md
```

## 💻 Setup & Installation

### Step 1: Install Dependencies

```bash
pip install -r requirements.txt
```

### Step 2: Configure API Keys (`.env`)

Copy `.env.example` to `.env` and add your keys (never hardcode keys in source files):

```env
GROQ_API_KEY=your_groq_key_here
DATA_GOV_API_KEY=your_data_gov_in_key_here
```

- **Data.gov.in Agmarknet API Key**: Register for a free account at <https://data.gov.in>, open the *Current Daily Price of Various Commodities from Various Markets (Mandi)* API resource (`9ef84268-d588-465a-a308-a864a43d0070`), and generate an API key. If `DATA_GOV_API_KEY` is missing or the API is unavailable, the pipeline falls back safely and labels rows `data_source = "synthetic"`.
- **Open-Meteo Weather**: Free historical and 7-day forecast weather data — no API key required.
- **Groq API Key**: Optional for the AgriBot chat assistant (<https://console.groq.com>).

### Step 3: Run the Pipeline

```bash
# Run using cached data (fast):
python main.py

# Fetch fresh real mandi & weather data from APIs:
python main.py --refresh
```

### Step 4: Start the Dashboard

```bash
python dashboard.py
```

Open **http://localhost:8000** in your browser.

## 📈 Expected Outputs

The project generates:

- Agricultural mandi price forecasts.
- Model comparison results.
- Before-and-after hyperparameter tuning analysis.
- Daily arbitrage backtesting results.
- Latest mandi profit recommendations.
- Graphical performance analysis.

Generated outputs are stored in the `results/` directory.

## 🔮 Future Scope

- Integration with live agricultural mandi price APIs.
- Real-time weather data integration.
- Support for multiple crops and agricultural markets.
- Interactive farmer-friendly dashboard.
- Improved forecasting using advanced machine learning and deep learning models.
- Deployment as a cloud-based agricultural decision-support platform.

## 🗣️ Chat Layer: Multilingual Voice Assistant (contributed by Ankit)

AgriBot, the chat panel on the dashboard (🌾 button), now answers farmers in **English, Hindi and
Punjabi**, by typing or by voice, and shows its answer as a **recommendation card**. It sits on top of
the existing pipeline: it only reads the CSVs in `results/` and never changes the ML code.

The one rule behind every design choice: **every number a farmer sees (price, profit, distance, days,
accuracy) comes from a tool result, never from LLM text.** The LLM only chooses which tool to call and
words the answer; cards are built straight from the tool JSON.

### Architecture

```mermaid
flowchart LR
    U["Farmer<br/>(type / 🎤 voice / farmer-mode form)"] --> UI["Chat panel<br/>dashboard.py"]
    UI -->|"POST /api/chat<br/>{message, lang, history, form?}"| RC["run_chat()<br/>chat_engine.py"]
    RC --> SC{"Supported?<br/>chat_scope.py"}
    SC -- "no (Rice, Mumbai…)" --> NS["Polite 'not supported yet'<br/>in en / hi / pa"]
    SC -- "farmer-mode form" --> OB
    SC -- yes --> PC["Provider chain<br/>llm_provider.py"]
    PC --> G["1. Gemini<br/>(google-genai)"]
    G -. "fail / 12 s timeout, after 1 retry" .-> Q["2. Groq<br/>(if key set)"]
    Q -. "fail / timeout, after 1 retry" .-> OB["3. Offline rule-based bot<br/>offline_bot.py"]
    G & Q & OB --> T["tool_* functions<br/>chat_engine.py"]
    T --> CSV[("results/*.csv<br/>+ live Agmarknet")]
    T --> CARD["Card builder<br/>chat_cards.py"]
    RC --> R["{reply, card, tools_used,<br/>provider, lang, data_source}"]
    CARD --> R
    R --> UI
    UI --> V["🔊 Read aloud / Suno<br/>speechSynthesis"]
```

### Provider fallback chain

| Order | Provider | Used when | Config (`.env`) |
|---|---|---|---|
| 1 | Gemini (function calling, `google-genai`) | `GEMINI_API_KEY` is set | `GEMINI_API_KEY`, `GEMINI_MODEL` |
| 2 | Groq (`openai/gpt-oss-120b`) | `GROQ_API_KEY` is set | `GROQ_API_KEY` |
| 3 | Offline rule-based bot | always last; only one when `DEMO_MODE=1` | none |

Each LLM provider gets a **12 s timeout and 1 retry** before the next one is tried. A bad key or
unknown model is not retried. The offline bot needs no internet and no key: it detects crop, mandi,
quantity and intent with synonym lists and calls the same tools directly, so **the chat always
answers**. `GET /api/health` shows the active provider, the chain, recent provider errors and the data
source.

### Languages

- Language picker in the chat header: English, हिन्दी, ਪੰਜਾਬੀ. Replies come back in the picked
  language even if the farmer writes in another one.
- Understands English, **Hinglish** (`pyaz amritsar se kahan bechu`), Devanagari and Gurmukhi, plus
  common spelling mistakes (`potatoe`, `amritsr`, `jaipr`).
- Crop and mandi names are shown in the farmer's language; money uses Indian grouping (₹1,23,456).
- Only crops and mandis that have data (`config.py`: Potato, Onion, Tomato, Wheat; Amritsar, Jalandhar,
  Ludhiana, Phagwara → Delhi, Chandigarh, Jaipur) are offered. Anything else gets a polite reply that
  lists what is supported.
- All language data lives in `lang_data.py`.

### Cards and farmer mode

- When a recommendation or forecast tool runs, `/api/chat` also returns a `card`: crop, quantity,
  origin, best mandi (highlighted), net profit per quintal, total for the quantity, distance, days,
  best day to sell, price at the farmer's own mandi and a top-3 mandi bar comparison.
- If `table_best_time_to_sell.csv` or `table_multi_mandi_comparison.csv` is missing, that row is simply
  hidden.
- Badge: **Demo data** when the pipeline ran on synthetic data, **Live Agmarknet data** when it ran on
  real data.
- **Sell today (live):** "where should I sell" questions first use today's real Agmarknet prices
  (`live_sell.py`): each mandi's best market (district sub-markets shown as "Sahnewal APMC (Ludhiana
  district)"), net per quintal after transport, mandi fee and loading, total for the quantity. The card
  badge then reads **Live Agmarknet · <date>** and lists "No price today: ...". The model's forecast is
  shown only on a separate "Prediction (demo data)" line, and a live-vs-predicted gap above 30 % is always
  stated. With no live price today, the chat says so and gives the prediction instead.
  `python3 live_sell.py` prints the live-vs-predicted table for all 4 crops.
- **🔊 Suno** reads a one-line summary of the card in the farmer's language.
- **👨‍🌾 Farmer mode**: crop dropdown, quantity in quintal and origin mandi (supported values only,
  local names) → instant card, no LLM needed. Follow-ups such as "aur Delhi mein?" reuse the crop,
  mandi and quantity from the conversation. Quick-reply chips suggest the next question.
- Works on a phone-width screen (380 px) with big tap targets.

### Voice flow

1. 🎤 mic button → browser `SpeechRecognition` in `en-IN` / `hi-IN` / `pa-IN` → text appears in the
   input and is sent automatically.
2. The reply text (and the card summary on **Suno**) is cleaned (markdown, emoji, `qtl` → "quintal")
   and spoken with `speechSynthesis`. Digits are never changed.
3. 🔊 in the header turns automatic read-aloud on or off; each reply has its own replay button.
4. Punjabi: if the device has no Punjabi voice, the text is transliterated Gurmukhi → Devanagari and
   read with a Hindi voice (a one-time note says so).

5. 🗣️ **Hands-free:** after the bot finishes speaking, the mic starts listening again by itself
   (switches off after two silent tries, on a mic error or when the panel closes).

Manual voice test steps: [`VOICE_TEST_CHECKLIST.md`](VOICE_TEST_CHECKLIST.md).

### Interactive conversation

- **Asks one thing at a time:** "Where should I sell onion?" without a quantity gets "How much onion do
  you have?" with buttons 5 / 10 / 25 / 50 quintal and ✏️ Other; then "From which mandi?" with the four
  Punjab mandis. "Where should I sell my crop?" first shows 🥔 🧅 🍅 🌾. Tapping or typing the answer
  continues; this happens before any LLM call, so it works the same in offline / `DEMO_MODE`.
- **Follow-up chips** under every answer, e.g. after where-to-sell: "Wait 3 days?", "Cost to Jaipur?",
  "Today's price?" (in the chosen language).
- **Card quantity stepper:** −/+ or type a quantity; totals are recomputed in the browser from the
  card's per-quintal numbers (no server call, no LLM).
- **Sell today or wait?** on the card: net profit today / in 3 days (/ in 7 days when that is the
  pipeline's best day; the pipeline does not save a 7-day forecast) from the best-time-to-sell results,
  labelled "Prediction (demo data)" on synthetic data, hidden if that data is missing.
- **Share on WhatsApp:** opens `wa.me` with a short summary (crop, quantity, best market, net amount,
  data source, date) in the chosen language.
- **Today's prices strip** in the greeting: one real Agmarknet price per crop; crops that time out are
  left out, and no strip is shown if Agmarknet gives nothing.

### How to run

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # add GEMINI_API_KEY (and optionally GROQ_API_KEY, DATA_GOV_API_KEY)
python3 dashboard.py          # open http://localhost:8000 in Chrome, click 🌾
python3 -m pytest             # 103 chat-layer tests, offline, no network needed
```

**`DEMO_MODE=1`** in `.env` forces the offline bot: no LLM calls and no API keys needed. Use it for a
demo on unreliable Wi-Fi. The cards, languages, farmer mode and read-aloud all work the same; only
the reply wording is template-based instead of LLM-written.

### Honest limitations

- **Browser speech support:** voice input works in Google Chrome (and Edge) only; Firefox and Safari
  have no `SpeechRecognition`, so the mic button is hidden and a "use Chrome" hint is shown. Chrome's
  recognition sends audio to Google and needs internet. The mic only works on `localhost` or HTTPS.
- **Punjabi voice:** most laptops have no Punjabi (`pa-IN`) text-to-speech voice, so Punjabi is read by
  a Hindi voice after transliteration. It is understandable but the accent is Hindi. Punjabi speech
  recognition quality is lower than Hindi or English.
- **Synthetic vs real data:** the current `results/` were produced from **synthetic demo data**
  (`results/progress_summary.txt` says `Data source : synthetic`), so forecasts, profits and accuracy
  are demonstrations, not market advice. The chat says so in its answers and the card shows a
  "Demo data" badge. Only the "today's price" and "sell today" answers from the live Agmarknet API are real
  prices, and they are labelled separately. Agmarknet often times out for a state; those mandis are
  listed as "Agmarknet did not respond", not as "no price".
- Only 4 crops and 7 mandis are covered, because the pipeline only has data for those.
- LLM wording can vary between runs; the numbers cannot, because they come from the tools.

## 📡 Running on REAL Agmarknet history (branch `model-v2`)

The original `main.py` uses `data_loader.py`, which only gets *today's* prices from the API, so in practice it
runs on synthetic fallback data. The real-data path below uses three years of real daily mandi prices instead.
No teammate file is modified; the same modules are imported and called.

**Source:** data.gov.in resource `35985678-0d79-46b4-9ed6-6f13308a1d24`, "Variety-wise Daily Market Prices Data
of Commodity" (DMI, Ministry of Agriculture & Farmers Welfare), Government Open Data License – India.
It covers 2023-01-01 to 2026-11-28 for our crops and mandis. It has **no arrivals column**.

```bash
python3 historical_data.py   # once: fetch + clean -> data/processed/real_history.csv (needs DATA_GOV_API_KEY)
python3 main_real.py         # real-data pipeline -> results/ (same files main.py writes)
python3 dashboard.py         # badge shows "Real Data", the chat drops all "demo data" labels
python3 main.py              # synthetic / data_loader pipeline, unchanged (fallback)
```

| File | What it does |
|---|---|
| `historical_data.py` | Fetches per crop, state, district and year. Cleans the data: modal price only, placeholder (< Rs 50) and min/max-inconsistent rows dropped, rolling-median outliers removed, markets mapped with `data_loader._match_canonical_mandi`, one row per date-crop-mandi. |
| `real_pipeline.py` | Converts the history to the `get_price_data()` schema with `data_source="real"`. Each series is made daily, with forward-fill for gaps of at most 3 days only. Arrivals are set to 0 on every row, so that feature is constant and neutral. Applies the exclusion rule. |
| `main_real.py` | Weather merge, then modules 1, 2, 5, 3, 4 in `main.py` order. Writes `results/progress_summary.txt` with `Data source : real`, the date range and the exclusions. |
| `model_v2.py`, `compare_models.py` | Experimental pooled delta model. Compared with the current models on the same test rows: `results/v2_comparison.csv`. |

**Exclusion rule:** a crop-mandi series is dropped if it has fewer than 365 days of real prices, or more than
40% of days missing since 2024-01-01. Dropped series are never filled with synthetic data. The reasons are in
`results/real_data_exclusions.csv`, and the chat answers honestly in en/hi/pa, for example: "Not enough real
Agmarknet data for Wheat at Amritsar ... Wheat is supported at Delhi and Jaipur."

| Excluded | Why |
|---|---|
| Phagwara (Potato, Onion, Tomato) | Phagwara APMC appears in the data only from 2025-11-01 (about 300 days, about 70% missing) |
| Wheat at Amritsar, Jalandhar, Ludhiana | Punjab wheat trades only in Apr–May at procurement prices (116–158 days, about 90% missing) |
| Wheat at Phagwara, Chandigarh | No wheat rows at all |

The pipeline keeps 20 series: 3 vegetables at 6 mandis, plus Wheat at Delhi and Jaipur.

**Real-data accuracy (current models vs Naive "price stays the same").** These are means over the 20 series on
the chronological 20% test split, from `results/table_model_comparison_by_horizon.csv`:

| Horizon | Naive RMSE / MAE / MAPE | Best tuned (Ridge) RMSE / MAE / MAPE |
|---|---|---|
| 1 day | 256 / 151 / 9.97% | 228 / 155 / 10.60% |
| 3 days | 308 / 200 / 12.93% | 273 / 196 / 13.63% |
| 7 days | 315 / 206 / 12.77% | 315 / 231 / 16.53% |

Honest reading: on real prices the models cut the big misses (RMSE) at 1 and 3 days. They do **not** beat Naive
on the typical miss (MAE / MAPE), and at 7 days they are no better than Naive at all. One reason is that many
Agmarknet reports repeat the previous price: 20–40% of rows at some Punjab mandis. Those repeats make Naive hard
to beat. The synthetic-data numbers (MAPE about 3%) do not carry over to real data.

Known gaps:
- The dashboard's "Records" counter still counts `data/processed/prices_all.csv` (synthetic). That code is in
  `/api/summary`, outside the chat panel, so it was left unchanged.
- The live "sell today" feed is empty early in the morning, before mandis report. At those times the chat
  falls back to the model's prediction.

## 👨‍💻 Author

**Nitin Sheshma**

B.Tech – Computer Science and Engineering

Lovely Professional University

GitHub: [NitinSheshma](https://github.com/NitinSheshma)

---

⭐ If you find this project interesting, consider giving the repository a star!

**Project:** AgriArbitrage – AI-Based Crop Price Prediction and Profit Optimization System.