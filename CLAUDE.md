# CLAUDE.md — AgriArbitrage

## Project summary
AgriArbitrage is a crop price prediction and mandi arbitrage tool built by teammates (final year project).
`main.py` loads Agmarknet (data.gov.in) prices or a synthetic fallback, trains Ridge / Random Forest / Gradient
Boosting models with GridSearchCV + TimeSeriesSplit, and writes forecasts, net-profit recommendations and
backtests to `results/`. `dashboard.py` serves a local web dashboard plus **AgriBot**, a Groq tool-calling chat
assistant (`chat_engine.py`). Our work: add a multilingual (English/Hindi/Punjabi), voice-enabled, farmer-friendly chat layer on top of AgriBot.
**Priority: live class demo ~2026-12-02. Reliability over features**: every phase must leave the demo working.

## How to run
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # GEMINI_API_KEY, GEMINI_MODEL, GROQ_API_KEY (optional), DATA_GOV_API_KEY (optional), DEMO_MODE
python3 main.py               # pipeline on cached data (~15 min); --refresh fetches fresh API data
python3 dashboard.py          # http://localhost:8000
```
Always use `python3` / the `.venv`. `.venv/` must stay in `.gitignore`.

## HARD RULES
1. **Never modify** these files/dirs: `price_prediction.py`, `mandi_comparison.py`, `mandi_recommendation.py`,
   `best_time_to_sell.py`, `profit_calculator.py`, `weather.py`, `data_loader.py`, `data_fetcher.py`,
   `main.py`, `config.py`, `results/`.
2. **Only** `chat_engine.py`, the chat panel section of `dashboard.py` (plus the `/api/chat` route and any new
   chat routes in `DashboardHandler`), and **new files** may change.
3. Keep `run_chat(message, history, client_ip)` working with the same signature and a return dict that still has
   `reply` (str) and `tools_used` (list[str]). New keys may be added; dashboard.py has a fallback stub with
   the same signature.
4. API keys only via `.env` (loaded by python-dotenv). Never hardcode keys; never commit `.env`.
5. No heavy dependencies. No frontend build step: plain HTML/CSS/JS inside `dashboard.py` (or new static
   files served by it). CDN `<script>` tags are fine (Chart.js already comes from jsDelivr).
6. Every number shown to a farmer (price, profit, distance, days, accuracy) must come from a tool result,
   never from LLM text. Translation/voice layers must not alter numbers.
7. Commit after every working step.
8. **Provider chain:** Gemini is primary (`GEMINI_API_KEY`, `GEMINI_MODEL` in `.env`, official `google-genai`
   SDK with function calling) → Groq (only if `GROQ_API_KEY` is set) → OFFLINE rule-based mode that calls the
   `tool_*` functions directly with no LLM. `DEMO_MODE=1` in `.env` forces offline mode. Each provider gets a
   12 s timeout + 1 retry before falling to the next. The chat must always answer, even with no keys/network.
9. **Supported scope = only what has data:** crops and mandis from `config.py` (`CROPS`, `BUY_MANDIS`,
   `SELL_MANDIS`). The chat, offline parser, suggestion chips and farmer-mode dropdowns offer only these.
   Anything else (Rice, Garlic, Mumbai, ...) gets a polite reply in the farmer's language that it is not
   supported yet, listing what is. Handle this in the chat layer; never edit `config.py`.

## Key facts
### chat_engine.py
- Tool functions (pure Python, no LLM inside): `tool_get_recommendations(crop, origin_mandi="Amritsar")`,
  `tool_calculate_profit(crop, buy_price, sell_price, distance_km=None, days_held=None, origin_mandi="Amritsar", sell_mandi=None)`,
  `tool_get_price_forecast(crop, mandi)`, `tool_get_model_info()`.
- `TOOL_DEFS` (OpenAI/Groq JSON-schema list) is defined in `chat_engine.py` right after the tool functions
  (~line 343); `TOOL_FN` maps tool names to functions just below it; `SYSTEM_PROMPT` follows.
- Provider is hardwired to Groq: `GROQ_MODEL = "openai/gpt-oss-120b"`, client created inside `run_chat`,
  `MAX_TOOL_ROUNDS=5`, `MAX_MSG_CHARS=500`, `MAX_HISTORY_MSGS=10`, temperature 0.2.
- Per-IP rate limit in `check_rate_limit` (10 requests / 60 s, in-memory).
- `calculate_profit` delegates to `profit_calculator.calculate_net_profit` (fallback inline formula if import fails).
- Tools read CSVs from `results/`: `arbitrage_recommendation_latest.csv`, `table_model_comparison.csv`,
  `table_arbitrage_backtest.csv`, `table_multi_mandi_comparison.csv` and `table_best_time_to_sell.csv`.
- **`table_multi_mandi_comparison.csv` and `table_best_time_to_sell.csv` may be missing.** Tools fall back or
  skip those parts; cards must degrade gracefully (hide that row) instead of erroring.
- `VALID_CROPS` adds Rice and Garlic, and `VALID_MANDIS` adds Mumbai, Ahmedabad, Lucknow, Bangalore, but the
  pipeline has no data for them. The chat layer must narrow scope to config.py names (rule 9).
- Multilingual (phase 3): all language data lives in `lang_data.py` (synonyms, local names, UI strings,
  offline templates in en/hi/pa). `run_chat(..., lang=None)` takes the picker language (optional kwarg);
  `/api/chat` reads `lang` from the body; chat UI strings are served as `/chat_i18n.js`.
- Voice (phase 4): browser-only, in the chat `<script>` of `dashboard.py` (`toggleMic`, `speakText`,
  `stopSpeaking`, `toggleTts`). Voice strings + `TTS_REPLACE` unit expansions live in `lang_data.py`
  `UI_STRINGS`. Punjabi falls back to a Hindi voice via Gurmukhi→Devanagari transliteration.
  Manual test steps: `VOICE_TEST_CHECKLIST.md`.
- Clear voice (2026-11-30): `tts_server.py` + `POST /api/tts {text, lang}` -> MP3 from Google Translate's
  speech endpoint via `requests` (no new dependency; real Punjabi voice). Browser plays server audio first,
  falls back to speechSynthesis on any failure (2 min back-off). `TTS_SERVER=0` disables it.
  `cleanForSpeech(text, lang)` says money as words ("1163 rupees 80 paise", same value) and drops
  grouping commas. Voice ranking prefers Google/enhanced voices over compact Mac voices.
- Neural voice (2026-11-30): `tts_server` engine chain edge -> google (`TTS_ENGINE=auto|edge|google`).
  Edge = optional `edge-tts` (installed 2026-11-30, v7.4.1; en-IN NeerjaExpressive, hi-IN Swara, ~2 s/sentence;
  free list has no pa-IN neural voice, so Punjabi = Google; `TTS_VOICE_PA=hi-IN-SwaraNeural` reads Punjabi via transliteration). Response header
  `X-TTS-Engine`. Browser ranking puts "Natural" voices (Edge browser) first. pip installs are blocked for
  Claude here: the user runs `pip install edge-tts`.
- Cards (phase 5): `chat_cards.build_card()` turns tool JSON into `run_chat(...)["card"]`; farmer-mode form
  goes in as `run_chat(..., form={crop, quantity_qtl, origin_mandi})` (offline bot, no LLM).
  `tool_get_mandi_comparison` feeds the card's local-price row and is not in `TOOL_DEFS`.
- Tests (phase 6): `python3 -m pytest` (pytest.ini -> `tests/`, fixture CSVs, no network).
- Live sell today: `live_sell.tool_get_live_sell_options(crop, origin_mandi, quantity_qtl)` (re-exported in
  chat_engine, first in `TOOL_DEFS`). Net = live modal − transport − 2% fee − loading (profit_calculator,
  days_held=0, no shrinkage). Offline where-to-sell and farmer mode use it first; card type `live_sell`.
  `python3 live_sell.py` prints live vs predicted for all crops. Agmarknet times out often per state.
- Interactive (phase 7): `chat_flow.py` slot-filling (asks crop → quantity → origin mandi one at a time,
  `options` + `pending` in the response; the browser sends `pending` back) and `followups` chips for every
  answer. Offline `cost` intent. `sell_timing.tool_get_sell_timing` = card `timing` (today/+3/+7; +7 only if
  it is the pipeline's best day, 7-day forecast is not saved). `live_strip.py` + `GET /api/live_strip`.
  Card stepper / WhatsApp share / hands-free are browser-only. `run_chat(..., pending=None)`.
- Sell locally (audit 2026-11-30): recommendation net = gain over selling at the origin mandi
  (buy_price = origin's latest price). If every option is negative, `chat_cards.local_sale()` →
  reply/card/best-time say "sell locally in <origin>"; card key `sell_local`; live_sell
  `prediction.sell_local`; an LLM reply in that case is replaced by the offline answer.
  `offline_bot._from_history` also reads bot replies (tapped "10" / bare mandi survive follow-ups).

### dashboard.py
- Standard library only: `ThreadingHTTPServer` + `DashboardHandler` on port 8000 (`0.0.0.0`).
- `page_html()` returns the whole page as one raw string. The chat panel is the last block of that string,
  under the `AGRIBOT CHAT ASSISTANT` comment: its own `<style>` (`#chat-fab`, `#chat-panel`, ...), the panel
  markup (header, 3 suggestion buttons, `#chat-messages`, `#chat-input` textarea with maxlength 500,
  `#chat-send`), and a `<script>` with `toggleChat`, `appendMsg` (escapes HTML, renders `**bold**` and newlines,
  shows "Based on: <tools>"), `sendChat`, and the 60 s auto-refresh that skips reload while chat is open.
- Frontend calls `POST /api/chat` with `{message, history}` (history = last 10 messages). Handler in
  `do_POST` trims message to 500 chars, takes client IP from `X-Forwarded-For` or the socket, calls
  `run_chat`, returns its dict as JSON.
- Other routes: `GET /`, `/api/csv/<name>`, `/api/files`, `/api/summary`, `/results/<file>`.
- `chat_engine` is imported in a try/except; on ImportError a stub `run_chat` is used.

### config.py
- Crops: Potato, Onion, Tomato, Wheat (`CROPS`; Wheat has MSP 2275).
- Buy mandis (Punjab, `BUY_MANDIS`): Amritsar, Jalandhar, Ludhiana, Phagwara. `DEFAULT_BUY_MANDI = "Amritsar"`.
- Sell mandis (`SELL_MANDIS`): Delhi, Chandigarh, Jaipur.
- Costs: freight Rs 0.22/qtl/km, mandi fee 2%, loading Rs 15/qtl, holding fallback Rs 2/qtl/day.

### Data source (synthetic vs real)
- Each price row has a `data_source` column (`real` or `synthetic`), set in `data_loader.py`.
- `main.py` decides the overall source (real only if real rows ≥ synthetic) and writes `Data source : <x>`
  to `results/progress_summary.txt`.
- `dashboard.py` `/api/summary` regex-parses that line and the page shows a badge plus a demo-data banner.
- `main.py` still produces **synthetic** results. On branch `model-v2`, `main_real.py` produces **real** results
  (see "Real data" below); whichever ran last owns `results/`. The chat is honest either way (demo-data labels
  only when synthetic). Synthetic results from 2026-11-27 are backed up in `results/synthetic_backup_2026-11-30/`.

### Real data (branch model-v2, not merged)
- Source: data.gov.in resource `35985678-0d79-46b4-9ed6-6f13308a1d24` (Variety-wise Daily Market Prices), 2023+,
  no arrivals column. `historical_data.py` -> `data/processed/real_history.csv`.
- `real_pipeline.py` (schema, daily ffill <= 3, arrivals=0, exclusion rule: < 365 days or > 40% missing since
  2024-01-01) + `main_real.py` (same modules/order as main.py, writes `results/real_data_exclusions.csv` and a
  real `progress_summary.txt`). 8 series excluded: Phagwara (all crops), Wheat at Amritsar/Jalandhar/Ludhiana/
  Phagwara/Chandigarh. Never fill excluded series with synthetic data.
- Chat: `chat_scope.series_check` gives the localized "not enough real data" reply (lang_data `excluded`);
  `excluded_pairs()` is empty unless data source is real. `gap_key()` picks `ls_gap` vs `ls_gap_real`.
- `model_v2.py` / `compare_models.py`: pooled delta model experiment (results/v2_comparison.csv). XGBoost needs
  libomp on macOS; model_v2 re-execs with sklearn's bundled libomp if it is missing.
- Known gap: dashboard "Records" counts `data/processed/prices_all.csv` (/api/summary, not editable by us).

### Repo notes
- `.gitignore` excludes `.env`, `.venv/`, `data/`, `results/`. Baseline commit holds source/config only;
  `results/`, `data/`, the root `graph_*.png` and `progress_summary.txt` are left uncommitted for now
  (to be committed separately once the user's data refresh finishes).
- Never run `main.py`/`dashboard.py` or touch `results/`/`data/` unless the user says the refresh is done.
  Use `python3` / `.venv` in this folder to run anything.
- Git was initialised by us; the first commit is the untouched teammates' baseline.

## Planned phases
1. ✅ Setup: git baseline + this file.
2. **Provider layer:** Gemini (primary, google-genai function calling) → Groq → offline rule-based tool calls;
   `DEMO_MODE=1` forces offline; 12 s timeout + 1 retry per provider; `GET /api/health` reports the active
   provider and data source.
3. ✅ **Multilingual:** en/hi/pa language picker; synonym map for crops/mandis/intents incl. Hinglish,
   Devanagari and Gurmukhi; Indian number format (e.g. ₹1,23,456); unsupported-scope replies in all 3 languages.
4. ✅ **Voice:** Web Speech API mic input + `speechSynthesis` spoken replies; Hindi voice fallback for Punjabi.
5. ✅ **Cards + farmer mode:** cards built from tool JSON (numbers never from LLM text), data-source badge,
   missing-CSV rows hidden, mobile-friendly farmer mode with config.py-only dropdowns.
6. ✅ **Tests + docs:** offline-mode tests in 3 languages, provider fallback tests, README section,
   `CHANGES_CHAT_LAYER.md`.
7. ✅ **Interactive conversation:** slot-filling with tap buttons, contextual follow-up chips, card quantity
   stepper, sell today vs wait, WhatsApp share, live prices greeting strip, hands-free mic.
8. ✅ **Real data (model-v2 branch):** historical_data.py, real_pipeline.py, main_real.py, exclusions, honest chat.
