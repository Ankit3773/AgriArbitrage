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
| `live_sell.py` | Real "sell today" recommendation (`get_live_sell_options` tool). Takes today's Agmarknet prices at every `config.py` mandi; per mandi the market with the highest modal price is its best option (district sub-markets like "Sahnewal APMC (Ludhiana district)" included) plus the min-max range across its markets. Net per quintal = live modal − transport − mandi fee − loading, itemised by `profit_calculator.calculate_net_profit` (imported, not edited) with `days_held=0` and no shrinkage. Ranks mandis, returns best, top 3, total for the quantity, arrival date, mandis with no price today and mandis Agmarknet did not answer for. Live-vs-predicted gap % per mandi; above 30 % it is flagged so the reply leads with the live price and says the model (demo data) differs. No live price → honest message plus the model's prediction. `python3 live_sell.py` prints the live-vs-predicted table for all 4 crops. |
| `chat_cards.py` | Builds the recommendation card from tool JSON (best mandi, net/total profit, distance, days, best day to sell, local mandi price, top-3 comparison, data-source badge, one-line localized summary for "🔊 Suno"). Rows for missing optional CSVs are left out; any error means "no card", never a broken reply. |
| `tests/conftest.py` | Test setup: fixture CSVs instead of `results/`, `DEMO_MODE=1`, live prices stubbed (no network), rate limiter reset. |
| `tests/test_offline.py` | 15 offline queries (5 per language incl. Hinglish and typos) checking detected crop/intent/mandi/quantity and the card; card numbers equal tool JSON; follow-up via history; farmer-mode form in 3 languages. |
| `tests/test_unsupported.py` | Unsupported crops/mandis in en/hi/pa (also with LLM mode on, and via the farmer form) get the polite reply and no tool call. |
| `tests/test_fallback.py` | Mocked Gemini failing → Groq → offline, retry counts, non-retryable errors, timeout, no keys, `DEMO_MODE`; cards with `table_best_time_to_sell.csv` and/or `table_multi_mandi_comparison.csv` missing, and with no recommendation CSV at all. |
| `tests/test_live_sell.py` | Mocked Agmarknet (some mandis, none, API down, partial outage, exception): ranking and costs checked against a hand calculation and against `profit_calculator`; best-market-per-mandi and range; gap % and the 30 % flag; offline replies and live card in en/hi/pa; farmer mode; LLM replies get the live label and gap note. |
| `tests/fixtures/results/*` | Small synthetic copy of the result CSVs so the tests do not depend on a pipeline run. |
| `pytest.ini` | Limits pytest to `tests/` (the root `test_api.py` is a manual API script that calls the network). |
| `VOICE_TEST_CHECKLIST.md` | Manual steps for mic input and read-aloud in Chrome (cannot be automated). |
| `CLAUDE.md` | Project rules and the phase plan for the chat layer. |
| `CHANGES_CHAT_LAYER.md` | This file. |
| `chat_flow.py` | Phase 7 slot-filling and follow-up chips, in front of every provider. A where-to-sell / profit / cost question needs crop, quantity and origin mandi; other crop questions need the crop. One missing item is asked at a time with tap `options` (crops with 🥔🧅🍅🌾, 5/10/25/50 quintal + "other", `config.py` origin mandis only). The open question travels as `pending` (server → browser → server, validated, forged values dropped); a tap or a typed answer ("12", "Ludhiana", "ਕਣਕ") continues it, an unclear answer re-asks, a new question replaces it. When the slots came from taps, the original question plus the collected slots goes to the provider. `followups()` gives 2-3 localized chips per answer by intent (after where-to-sell: wait 3 days?, cost to <mandi>?, today's price?), each worded so the offline parser maps it to the right intent. |
| `sell_timing.py` | "Sell today or wait?" (`tool_get_sell_timing`, not offered to the LLM): net profit per quintal today, in 3 days and in 7 days from the `best_time_to_sell` result. The pipeline's own best day is used as-is; the other horizons are computed with the same rule (`profit_calculator`, transit + d-1 wait days, best over sell mandis) from saved prices (today = current price, +3 = 3-day forecast). The pipeline does not save the 7-day forecast, so the +7 row only appears when 7 days is the best day. Missing CSV row → section hidden. |
| `live_strip.py` | Greeting strip: one real Agmarknet price per crop (`live_prices`), the 4 crops looked up in parallel inside a 20 s budget, cached 10 min (empty strip retried after 1 min). A crop that times out or has no price today is left out; no prices at all → no strip. |
| `tests/test_flow.py` | 38 tests: slot-filling with missing quantity / missing crop (then quantity, then mandi) / all present, in en/hi/pa; typed "other" quantity; unclear answer; new question replaces the open one; profit prices kept through the flow; forged `pending`; LLM mode asks before calling a provider; follow-up chips per intent and in 3 languages, each chip parsing to its intent and answering without a new question; cost breakdown; sell-timing numbers vs `profit_calculator`, hidden without the CSV; card fields for stepper/share; live strip with all / some / no prices. |

| `nearest_mandi.py` | Never-dead-end fallback chain (2026-12-02). For a crop × mandi that is excluded for lack of real data or has no price in the last 14 days (e.g. Wheat at Amritsar, Jalandhar, Ludhiana), and for "nearest / nearby / aas paas / najdeek / paas wali / ਨੇੜੇ / नज़दीकी mandi" questions, `tool_get_nearby_options` (LLM tool `get_nearby_options`) returns every level that has data, each with date and source: (1) same-district markets from `data/processed/real_history_markets.csv` (last reported price per market), (2) today's live Agmarknet price in every market of the origin's state (`live_prices.get_live_region_rows`, km estimated from district HQ coordinates × 1.25, shown with "~"), (3) the nearest `config.py` mandis with recent data ranked by `config.get_distance_km`, each costed with the chat's cost model (freight, 2% fee, loading, `crop_costs.py` transit loss) for the farmer's quantity, best one marked, (4) for wheat the MSP reference, (5) if nothing exists: one honest line, what does have data and a tap chip for the nearest mandi. A "no data" sentence already said in the conversation is not repeated (offline and LLM replies). Offline bot, slot flow (no quantity question for these cases), follow-up chips and the `nearby` card all use it. | The bot used to repeat "not enough data for Amritsar" and could not answer "nearest mandi". |
| `tests/test_nearby_fallback.py`, `tests/fixtures/history/` | Wheat@Amritsar "100 quintal gehun Amritsar se bechna hai" + follow-up "nearest mandi batao" in en/hi/pa, offline and Gemini mode (mocked Gemini that calls the tool, and one that only says "no data" and is replaced); numbers vs the cost model; Wheat@Jalandhar and Wheat@Ludhiana; Onion@Amritsar unchanged; nearby intent words; live state markets; the "truly nothing" case says it once and offers a chip. | Regression tests for the reported bug. |

### Note for the team: wheat MSP

`config.py` still has `"msp": 2275` for Wheat (an older season). The current MSP is **Rs 2,585/qtl for RMS 2026-27**
(DES MSP statement; PIB, Oct 2025). We did not edit `config.py` (project rule); the chat layer keeps its own constant
`nearest_mandi.WHEAT_MSP_RS_QTL = 2585` with its source and shows it as a reference line for wheat. Please update
`config.py` (and re-run the pipeline) if the pipeline's MSP logic should use the current value.

The cost model has no vehicle tier by quantity: freight is a flat `config.FREIGHT_PER_QTL_KM` (Rs 0.22/qtl/km) for any
load, so the nearby totals scale linearly with quantity.

## Changed files

| File | What changed | Why |
|---|---|---|
| `chat_engine.py` | Provider no longer hard-wired to Groq: `run_chat` now goes through `llm_provider.chat_with_tools`. Added `get_live_price` tool and `tool_get_mandi_comparison` (reads `table_multi_mandi_comparison.csv` for the card's "price at your mandi" row; not offered to the LLM). `run_chat(message, history, client_ip, lang=None, form=None)` keeps its signature and `reply` / `tools_used`, and adds `tool_results`, `provider`, `lang`, `data_source` and `card`. Scope check runs before any provider. Farmer-mode form requests are answered by the offline bot. | Reliability (always answers), multilingual replies, cards built from tool JSON. |
| `dashboard.py` | Only the chat panel section, the `/api/chat` route and new chat routes: language picker; voice (mic, read-aloud, replay, Punjabi via Hindi voice); card rendering with highlighted best mandi, CSS bars, badge and "🔊 Suno"; farmer-mode form with `config.py`-only localized dropdowns; quick-reply chips; full-screen layout with big tap targets under 480 px; panel height capped on short windows. Routes: `GET /api/health`, `GET /chat_i18n.js` (UI strings + supported scope), `/api/chat` reads `lang` and optional `form`. | Farmer-friendly multilingual voice UI. The rest of the dashboard is unchanged. |
| `chat_engine.py` (live sell) | `tool_get_live_sell_options` registered first in `TOOL_DEFS`; system prompt rule 10: for where-to-sell call it first and lead with "Based on today's real Agmarknet prices (<date>)", prediction only on its own "Prediction (demo data)" line, never hide a gap > 30 %. `run_chat` warms the live price cache before the LLM turn (outside the 12 s provider budget) and checks LLM replies: adds the live label / gap note if missing and drops the demo-data line for live numbers. | Real prices first; the model's synthetic forecast never overrides today's market. |
| `live_prices.py` (live sell) | States fetched in parallel, 15 s timeout, exact duplicate rows dropped, "Sweet Potato" variety rows no longer counted as Potato, `failed_states` reported, and a failed refresh keeps serving today's earlier good answer. | Agmarknet often times out per state; one slow state should not empty the answer. |
| `offline_bot.py`, `lang_data.py`, `chat_cards.py`, `dashboard.py` (live sell) | Where-to-sell intents (also farmer mode) call `get_live_sell_options` first, with en/hi/pa templates. Card type `live_sell`: badge "Live Agmarknet · <date>", "No price today", "Agmarknet did not respond", prediction row and gap note. | Same priority without an LLM. |
| `chat_scope.py`, `llm_provider.py` (live sell) | `*_inr` twins also for `net…` / `…_rs` keys; the demo-data line is only for predicted numbers. | Correct labels in LLM replies. |
| `requirements.txt` | Added `google-genai>=3.0.0` and `pytest>=8.0`. | Gemini provider; tests. |
| `.env.example` | Added `GEMINI_API_KEY`, `GEMINI_MODEL`, `DEMO_MODE`. | Provider chain configuration. Keys stay in `.env`, which is git-ignored. |
| `README.md` | New section "Chat Layer: Multilingual Voice Assistant (contributed by Ankit)". | Architecture, fallback chain, languages, voice flow, how to run, limitations. |

| `chat_engine.py`, `offline_bot.py`, `chat_cards.py`, `lang_data.py`, `dashboard.py` (phase 7) | `run_chat(..., pending=None)` runs `chat_flow.resolve` after the scope check and returns `options`, `pending`, `followups` (also for scope and farmer-mode replies). Offline bot: new `cost` intent ("Cost to Delhi?", kharcha, खर्च, ਖਰਚ) with an itemised breakdown from `calculate_profit` on the recommended route; best-time replies add the today / +3 / +7 lines. Cards: `timing` section, `as_of` date, summary parts so the browser can re-speak totals for a new quantity. `lang_data.py`: slot questions, chips, timing, share, strip and hands-free strings in en/hi/pa. Chat panel: option buttons (2 per row at ≤480 px), server follow-up chips under each reply, quantity stepper −/+/typed that recomputes every total in the browser from the card's per-quintal numbers (Indian format, the server's own string for the original quantity), "Sell today or wait?" section labelled "Prediction (demo data)" when synthetic, WhatsApp share button (`https://wa.me/?text=` + localized summary: crop, qty, best market, net amount, data source, date), today's prices strip in the greeting (tap a crop = ask its price), 🗣️ hands-free toggle that restarts the mic after the bot finishes speaking (off after 2 silent tries, on mic errors or when the panel closes). Routes: `GET /api/live_strip?lang=`, `/api/chat` reads optional `pending`. | Interactive, farmer-friendly conversation; every number still comes from a tool result. |

## Commits

1. `ea327b3` provider layer Gemini → Groq → offline, scope guard, `/api/health`
2. `2eb2eca` live Agmarknet price tool (`get_live_price`)
3. `484e55d` multilingual chat (English / Hindi / Punjabi)
4. `3e5d0f4` voice input and read-aloud (en/hi/pa)
5. `084b153` recommendation cards and farmer mode
6. `2bf4f6f` offline, unsupported-scope and provider-fallback tests
7. `3410b0b` keep the chat panel inside short desktop windows
8. `6dc53e1` docs: README chat-layer section and this file
9. `6004a28` live sell-today recommendation from Agmarknet prices
10. `d1acea9` live sell: LLM reply checks, docs
11. phase 7: interactive conversation (slot-filling, follow-up chips, stepper, sell today vs wait, WhatsApp share, live strip, hands-free)
12. chat audit: sell locally when every trip loses money, follow-ups keep tapped slots, kg units, Hinglish 'rukna', profit-with-prices skips quantity, wheat-without-origin reply (tests/test_audit_fixes.py)
13. nearby fallback chain (`nearest_mandi.py`, `get_nearby_options` tool, `nearby` card, wheat MSP reference)
