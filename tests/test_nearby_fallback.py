"""
Nearby fallback chain (nearest_mandi.py): the bot never dead-ends on "no data for Amritsar".

Real-data mode (results fixture + exclusions from test_real_data), per-market history from
tests/fixtures/history, "today" = 2026-12-02, live Agmarknet stubbed (no network).
"""
import pytest

import llm_provider
import nearest_mandi
from conftest import ask
from live_sell import sell_today_costs
from test_real_data import real_results  # noqa: F401  (fixture)

try:
    from config import get_distance_km
except ImportError:  # pragma: no cover
    get_distance_km = None

WHEAT_CASE = {  # (first message, follow-up, words that must be in the first reply)
    # Short farmer-style reply: status, the best nearby mandi with the total, MSP (the card has every market).
    "en": ("100 quintal gehun Amritsar se bechna hai", "nearest mandi batao",
           ["Amritsar: no current Wheat trade (last ₹2,590 on 25 May 2026, Majitha APMC).",
            "Best nearby: Delhi", "for 100 quintal", "Wheat MSP (RMS 2026-27): ₹2,585/qtl", "starts in April", "by June"]),
    "hi": ("अमृतसर से 100 क्विंटल गेहूं बेचना है", "नज़दीकी मंडी बताओ",
           ["अमृतसर: अभी गेहूं का कारोबार नहीं (आख़िरी भाव ₹2,590, 25 मई 2026, Majitha APMC)।",
            "सबसे अच्छा: दिल्ली", "100 क्विंटल के", "गेहूं का MSP (RMS 2026-27): ₹2,585/क्विंटल", "अप्रैल में शुरू", "जून तक"]),
    "pa": ("ਅੰਮ੍ਰਿਤਸਰ ਤੋਂ 100 ਕੁਇੰਟਲ ਕਣਕ ਵੇਚਣੀ ਹੈ", "ਨੇੜੇ ਦੀ ਮੰਡੀ ਦੱਸੋ",
           ["ਅੰਮ੍ਰਿਤਸਰ: ਹਾਲੇ ਕਣਕ ਦਾ ਵਪਾਰ ਨਹੀਂ (ਆਖ਼ਰੀ ਭਾਅ ₹2,590, 25 ਮਈ 2026, Majitha APMC)।",
            "ਸਭ ਤੋਂ ਵਧੀਆ: ਦਿੱਲੀ", "100 ਕੁਇੰਟਲ ਦੇ", "ਕਣਕ ਦਾ MSP (RMS 2026-27): ₹2,585/ਕੁਇੰਟਲ", "ਅਪ੍ਰੈਲ ਵਿੱਚ ਸ਼ੁਰੂ", "ਜੂਨ ਤੱਕ"]),
}


def _turns(lang, **kw):
    first, follow, _ = WHEAT_CASE[lang]
    r1 = ask(first, lang, **kw)
    history = [{"role": "user", "content": first}, {"role": "assistant", "content": r1["reply"]}]
    r2 = ask(follow, lang, history=history, **kw)
    return r1, r2


def _delhi_numbers():
    km = get_distance_km("Amritsar", "Delhi", use_osrm=False)
    c = sell_today_costs("Wheat", "Amritsar", "Delhi", 3016.0, km)
    return km, c["net_per_qtl"], round(c["net_per_qtl"] * 100, 2)


@pytest.mark.parametrize("lang", ["en", "hi", "pa"])
def test_wheat_amritsar_offline_then_nearest_followup(real_results, lang):
    r1, r2 = _turns(lang)
    for w in WHEAT_CASE[lang][2]:
        assert w in r1["reply"], (w, r1["reply"])
    for r in (r1, r2):
        assert r["tools_used"] == ["get_nearby_options"], r["reply"]
        assert r["card"]["type"] == "nearby"
        assert r["followups"]  # tap chips, never a dead end
    # follow-up: same origin and quantity from the conversation, no repeated "no current trade" sentence
    args = r2["tool_results"][0]["args"]
    assert args == {"crop": "Wheat", "mandi": "Amritsar", "quantity_qtl": 100.0}
    status = nearest_mandi.status_line(r1["tool_results"][0]["result"], lang)
    assert status in r1["reply"] and status not in r2["reply"]
    assert "MSP" in r2["reply"]


def test_wheat_amritsar_numbers_come_from_the_tool(real_results):
    r1, _ = _turns("en")
    res = r1["tool_results"][0]["result"]
    near = {o["mandi"]: o for o in res["nearest"]}
    assert set(near) == {"Delhi", "Jaipur"}          # Jalandhar/Ludhiana stale, Chandigarh/Phagwara excluded
    km, net, total = _delhi_numbers()
    d = near["Delhi"]
    assert (d["distance_km"], d["price_rs_qtl"], d["date"], d["market"]) == (km, 3016.0, "2026-11-27", "APMC Narela")
    assert d["net_per_qtl"] == net and d["total_net_rs"] == total and d["is_best"]
    assert [o["mandi"] for o in res["nearest"]] == sorted(near, key=lambda m: near[m]["distance_km"])
    card = r1["card"]
    assert card["best"]["mandi"] == "Delhi" and card["best"]["is_best"]
    assert card["status"] == "Amritsar: no current Wheat trade (last ₹2,590 on 25 May 2026, Majitha APMC)."
    assert card["msp"].startswith("🌾 Wheat MSP (RMS 2026-27): ₹2,585/qtl")
    assert [d["label"] for d in card["district"]] == ["Majitha APMC", "Rayya APMC", "Attari APMC"]
    assert all(d["stale"] for d in card["district"])
    from chat_scope import fmt_inr
    assert card["best"]["net_inr"] == fmt_inr(net, 2) and card["best"]["total_inr"] in r1["reply"]


@pytest.mark.parametrize("mandi,market,date_txt", [("Jalandhar", "Nakodar APMC", "8 May 2026"),
                                                    ("Ludhiana", "Jagraon APMC", "31 Jul 2026")])
def test_wheat_jalandhar_and_ludhiana(real_results, mandi, market, date_txt):
    r = ask(f"I want to sell 50 quintal wheat from {mandi}")
    assert r["tools_used"] == ["get_nearby_options"]
    assert f"{mandi}: no current Wheat trade (last ₹" in r["reply"]
    assert f"{date_txt}, {market})" in r["reply"]
    res = r["tool_results"][0]["result"]
    assert res["mandi"] == mandi and res["nearest"] and res["best"]
    assert "for 50 quintal" in r["reply"] and "MSP" in r["reply"]


def test_onion_amritsar_unchanged(real_results):
    r = ask("Where should I sell 10 quintal onion from Amritsar?")
    assert "get_nearby_options" not in r["tools_used"]
    assert r["tools_used"][0] == "get_live_sell_options"
    assert (r.get("card") or {}).get("type") != "nearby"
    assert "no current" not in r["reply"]


@pytest.mark.parametrize("msg,lang", [("nearest mandi for onion from Amritsar", "en"),
                                      ("amritsar ke aas paas pyaz ki mandi", "en"),
                                      ("najdeek mandi onion amritsar", "en"),
                                      ("paas wali mandi pyaz amritsar", "en"),
                                      ("ਅੰਮ੍ਰਿਤਸਰ ਤੋਂ ਪਿਆਜ਼ ਲਈ ਨੇੜੇ ਦੀ ਮੰਡੀ", "pa"),
                                      ("अमृतसर से प्याज़ के लिए नज़दीकी मंडी", "hi")])
def test_nearby_intent_words(real_results, msg, lang):
    r = ask(msg, lang)
    assert r["tools_used"] == ["get_nearby_options"], r["reply"]
    res = r["tool_results"][0]["result"]
    assert res["crop"] == "Onion" and res["mandi"] == "Amritsar" and res["origin_has_current_data"]
    assert nearest_mandi.status_line(res, lang) is None    # Amritsar has onion data: no "no trade" line
    assert res["nearest"][0]["mandi"] == "Jalandhar"


def test_mere_paas_is_not_nearby(real_results):
    r = ask("मेरे पास 10 क्विंटल प्याज है, अमृतसर से कहाँ बेचूं?", "hi")
    assert "get_nearby_options" not in r["tools_used"]


def test_live_state_markets_are_listed_with_distance(real_results, monkeypatch):
    import live_prices
    rows = [{"market": "Tarantaran APMC", "district": "Tarntaran", "state": "Punjab", "variety": "Dara",
             "min_price_rs_qtl": 2400.0, "max_price_rs_qtl": 2500.0, "modal_price_rs_qtl": 2450.0,
             "arrival_date": "02/12/2026", "config_mandi": None}]
    monkeypatch.setattr(live_prices, "get_live_region_rows",
                        lambda crop, states: {"rows": rows, "failed_states": [], "api_ok": True})
    r = ask("Sell 100 quintal wheat from Amritsar")
    assert "📡 Live today: Tarantaran APMC (Tarntaran) ₹2,450/qtl, ~25 km." in r["reply"]
    assert r["card"]["live"][0]["price_inr"] == "₹2,450"


def test_truly_nothing_says_so_once_and_offers_a_chip(real_results, monkeypatch, tmp_path):
    empty = tmp_path / "markets.csv"
    empty.write_text("crop,state,district,market,date,price,min_price,max_price,mandi\n", encoding="utf-8")
    monkeypatch.setattr(nearest_mandi, "MARKETS_PATH", empty)
    r1 = ask("Sell 100 quintal wheat from Amritsar")
    assert r1["tool_results"][0]["result"]["nothing"]
    line = "I could not find any Wheat price at Amritsar or at nearby mandis right now."
    assert line in r1["reply"] and "MSP" in r1["reply"]
    assert r1["followups"][0]["text"] == "Wheat price in Delhi?"   # tap button for the nearest mandi
    h = [{"role": "user", "content": "Sell 100 quintal wheat from Amritsar"},
         {"role": "assistant", "content": r1["reply"]}]
    r2 = ask("nearest mandi batao", history=h)
    assert r2["tools_used"] == ["get_nearby_options"]
    assert line not in r2["reply"]                                   # never the same sentence twice


# ── Gemini mode (mocked provider; the real tool runs) ────────────────────────
@pytest.fixture
def gemini(monkeypatch):
    monkeypatch.setenv("DEMO_MODE", "0")
    monkeypatch.setenv("SELL_ADVICE_LLM", "1")  # selling questions to the LLM (opt-in since 2026-12-03)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setattr(llm_provider, "_sdk_available", lambda module: True)
    attempts = {}
    monkeypatch.setattr(llm_provider, "_ATTEMPTS", attempts)
    return attempts


def _gemini_calls_tool(messages, tools, lang, tool_fn):
    """Like the model: reads the hint chat_engine adds and calls get_nearby_options."""
    import re
    hint = messages[-1]["content"]
    m = re.search(r"get_nearby_options\(crop=(\w+), mandi=(\w+)(?:, quantity_qtl=([\d.]+))?\)", hint)
    assert m, hint
    args = {"crop": m.group(1), "mandi": m.group(2)} | ({"quantity_qtl": float(m.group(3))} if m.group(3) else {})
    out = llm_provider.execute_tool("get_nearby_options", args, tool_fn)
    # a real model words each answer differently (the repeat guard replaces a verbatim repeat)
    reply = ("Gemini: Delhi is best (₹99,999)." if len(messages) <= 2 else
             "Gemini again: of the nearest mandis with data, Delhi pays most (₹99,999).")
    return {"reply": reply, "tools_used": ["get_nearby_options"],
            "tool_results": [{"tool": "get_nearby_options", "args": args, "result": out}]}


def test_gemini_does_not_repeat_the_status_line(real_results, gemini):
    status = "Amritsar: no current Wheat trade (last ₹2,590 on 25 May 2026, Majitha APMC)."

    def gem(messages, tools, lang, tool_fn):
        out = _gemini_calls_tool(messages, tools, lang, tool_fn)
        # a real model rewords it the second time ("..., Agmarknet history)"): still dropped
        out["reply"] = (status if not messages[1:-1] else status[:-2] + ", Agmarknet history).") + "\nBest: Delhi."
        return out
    gemini["gemini"] = gem
    r1, r2 = _turns("en")
    assert status in r1["reply"]
    assert "no current Wheat trade" not in r2["reply"] and "Delhi" in r2["reply"]
    # where to sell again: the LLM's reworded status line is dropped too
    h = [{"role": "user", "content": WHEAT_CASE["en"][0]}, {"role": "assistant", "content": r1["reply"]}]
    r3 = ask("Where should I sell it?", "en", h)
    assert r3["provider"] == "gemini"
    assert "no current Wheat trade" not in r3["reply"] and "Best: Delhi." in r3["reply"]


def _gemini_says_no_data(messages, tools, lang, tool_fn):
    return {"reply": "Sorry, no data for Amritsar.", "tools_used": [], "tool_results": []}


@pytest.mark.parametrize("lang", ["en", "hi", "pa"])
def test_gemini_mode_calls_nearby_tool(real_results, gemini, lang):
    gemini["gemini"] = _gemini_calls_tool
    r1, r2 = _turns(lang)
    assert r1["provider"] == "gemini"          # where to sell: the LLM with the tool
    for r in (r1, r2):                         # "nearest mandi?" is answered from the tool directly
        assert r["tools_used"] == ["get_nearby_options"]
        assert r["card"]["type"] == "nearby"
        assert "99,999" not in r["card"]["summary"]                 # card numbers from tool JSON only
    assert r2["tool_results"][0]["args"] == {"crop": "Wheat", "mandi": "Amritsar", "quantity_qtl": 100.0}
    _, net, _ = _delhi_numbers()
    assert r1["card"]["best"]["net_per_qtl"] == net


@pytest.mark.parametrize("lang", ["en", "hi", "pa"])
def test_gemini_no_data_reply_is_replaced(real_results, gemini, lang):
    gemini["gemini"] = _gemini_says_no_data
    r1, r2 = _turns(lang)
    for r in (r1, r2):
        assert r["provider"] == "offline"
        assert "no data for Amritsar" not in r["reply"]
        assert r["tools_used"] == ["get_nearby_options"]
        assert r["card"]["type"] == "nearby"
    for w in WHEAT_CASE[lang][2]:
        assert w in r1["reply"], (w, r1["reply"])


def test_nearby_tool_is_registered_for_the_llm():
    import chat_engine
    names = [d["function"]["name"] for d in chat_engine.TOOL_DEFS]
    assert "get_nearby_options" in names and "get_nearby_options" in chat_engine.TOOL_FN
    assert "get_nearby_options" in chat_engine.SYSTEM_PROMPT
