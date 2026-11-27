# Changes: chat layer (multilingual voice assistant)

Every file added or changed for the AgriBot chat layer, compared with the teammates' baseline commit
(`8973dfd baseline: teammates' original code`), and why.

**Not touched** (project rule): `price_prediction.py`, `mandi_comparison.py`, `mandi_recommendation.py`,
`best_time_to_sell.py`, `profit_calculator.py`, `weather.py`, `data_loader.py`, `data_fetcher.py`,
`main.py`, `config.py` and `results/`. The chat layer only reads `config.py` and the result CSVs.

## New files

| File | Why |
|---|---|
| `llm_provider.py` | Provider chain Gemini (`google-genai` function calling) → Groq (only if `GROQ_API_KEY`) → offline. 12 s timeout + 1 retry per provider, `DEMO_MODE=1` forces offline, `health()` for `/api/health`. Rejects tool calls for crops/mandis outside `config.py` and passes Indian-format rupee strings to the LLM so it copies numbers instead of rewriting them. |
| `offline_bot.py` | Rule-based bot with no LLM and no internet: detects crop, quantity, origin/sell mandi and intent (where to sell, forecast, profit, best time, accuracy, today's price), calls the `tool_*` functions directly and fills templates in en/hi/pa. Follow-ups ("aur Delhi mein?") reuse crop, origin and quantity from history. Farmer-mode form values override parsing. The last fallback, so the chat always answers. |
| `chat_scope.py` | Supported scope = `config.py` crops and mandis only; polite "not supported yet" replies in 3 languages; synonym-based crop/mandi detection (English, Hinglish, Devanagari, Gurmukhi) with typo tolerance; Indian number format (`fmt_inr`); data source from `results/progress_summary.txt`. |
| `lang_data.py` | All language data in one place: synonyms, unsupported words, local crop/mandi names, chat UI strings (served as `/chat_i18n.js`), voice strings, card/farmer-mode labels and offline reply templates in en/hi/pa. Templates hold no numbers. |
| `live_prices.py` | Today's real Agmarknet (data.gov.in) price for a supported crop/mandi, with district-market matching and caching, for the `get_live_price` tool. Never invents a price. |
| `chat_cards.py` | Builds the recommendation card from tool JSON (best mandi, net/total profit, distance, days, best day to sell, local mandi price, top-3 comparison, data-source badge, one-line localized summary for "🔊 Suno"). Rows for missing optional CSVs are left out; any error means "no card", never a broken reply. |
| `tests/conftest.py` | Test setup: fixture CSVs instead of `results/`, `DEMO_MODE=1`, live prices stubbed (no network), rate limiter reset. |
| `tests/test_offline.py` | 15 offline queries (5 per language incl. Hinglish and typos) checking detected crop/intent/mandi/quantity and the card; card numbers equal tool JSON; follow-up via history; farmer-mode form in 3 languages. |
| `tests/test_unsupported.py` | Unsupported crops/mandis in en/hi/pa (also with LLM mode on, and via the farmer form) get the polite reply and no tool call. |
| `tests/test_fallback.py` | Mocked Gemini failing → Groq → offline, retry counts, non-retryable errors, timeout, no keys, `DEMO_MODE`; cards with `table_best_time_to_sell.csv` and/or `table_multi_mandi_comparison.csv` missing, and with no recommendation CSV at all. |
| `tests/fixtures/results/*` | Small synthetic copy of the result CSVs so the tests do not depend on a pipeline run. |
| `pytest.ini` | Limits pytest to `tests/` (the root `test_api.py` is a manual API script that calls the network). |
| `VOICE_TEST_CHECKLIST.md` | Manual steps for mic input and read-aloud in Chrome (cannot be automated). |
| `CLAUDE.md` | Project rules and the phase plan for the chat layer. |
| `CHANGES_CHAT_LAYER.md` | This file. |

## Changed files

| File | What changed | Why |
|---|---|---|
| `chat_engine.py` | Provider no longer hard-wired to Groq: `run_chat` now goes through `llm_provider.chat_with_tools`. Added `get_live_price` tool and `tool_get_mandi_comparison` (reads `table_multi_mandi_comparison.csv` for the card's "price at your mandi" row; not offered to the LLM). `run_chat(message, history, client_ip, lang=None, form=None)` keeps its signature and `reply` / `tools_used`, and adds `tool_results`, `provider`, `lang`, `data_source` and `card`. Scope check runs before any provider. Farmer-mode form requests are answered by the offline bot. | Reliability (always answers), multilingual replies, cards built from tool JSON. |
| `dashboard.py` | Only the chat panel section, the `/api/chat` route and new chat routes: language picker; voice (mic, read-aloud, replay, Punjabi via Hindi voice); card rendering with highlighted best mandi, CSS bars, badge and "🔊 Suno"; farmer-mode form with `config.py`-only localized dropdowns; quick-reply chips; full-screen layout with big tap targets under 480 px; panel height capped on short windows. Routes: `GET /api/health`, `GET /chat_i18n.js` (UI strings + supported scope), `/api/chat` reads `lang` and optional `form`. | Farmer-friendly multilingual voice UI. The rest of the dashboard is unchanged. |
| `requirements.txt` | Added `google-genai>=3.0.0` and `pytest>=8.0`. | Gemini provider; tests. |
| `.env.example` | Added `GEMINI_API_KEY`, `GEMINI_MODEL`, `DEMO_MODE`. | Provider chain configuration. Keys stay in `.env`, which is git-ignored. |
| `README.md` | New section "Chat Layer: Multilingual Voice Assistant (contributed by Ankit)". | Architecture, fallback chain, languages, voice flow, how to run, limitations. |

## Commits

1. `ea327b3` provider layer Gemini → Groq → offline, scope guard, `/api/health`
2. `2eb2eca` live Agmarknet price tool (`get_live_price`)
3. `484e55d` multilingual chat (English / Hindi / Punjabi)
4. `3e5d0f4` voice input and read-aloud (en/hi/pa)
5. `084b153` recommendation cards and farmer mode
6. `2bf4f6f` offline, unsupported-scope and provider-fallback tests
7. `3410b0b` keep the chat panel inside short desktop windows
8. docs: README chat-layer section and this file
