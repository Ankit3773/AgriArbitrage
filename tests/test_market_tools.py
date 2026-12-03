"""
Market tools (2026-12-03): market_tools.py + price_trend.py, offline, fixture data.

  * get_price works for ANY commodity in the live district rows (cauliflower ...), not just our 4 crops,
    and says plainly that forecasts cover only our 4 crops; a commodity not traded today keeps the
    polite "not supported yet" reply
  * compare_mandis: price, date, source and km per mandi (2+ mandis or "nearby"), the highest flagged
  * price_trend: change over ~7 and ~30 days and the same week last year from real_history.csv,
    said in simple words ("₹200 up (8%) since last week")
  * mandi_info: the district's markets from real_history_markets.csv; timings are honestly missing
  * every number in the tool JSON carries a source and a date; cards: compare bars, trend line + arrow
"""
from pathlib import Path

import pytest

import chat_engine
import intent_router as ir
import market_tools as mt
import price_trend as pt
from conftest import ask

REAL_HISTORY = Path(__file__).resolve().parent / "fixtures" / "history" / "real_history.csv"


@pytest.fixture
def real_history(monkeypatch):
    import mandi_overview
    monkeypatch.setattr(mandi_overview, "REAL_HISTORY_PATH", REAL_HISTORY)
    pt._rh.update(key=None, data=None)
    yield
    pt._rh.update(key=None, data=None)


def _priced_rows(res):
    """Every dict in a tool result that holds a price (to check source + date on each number)."""
    out = []

    def walk(x):
        if isinstance(x, dict):
            if any(k == "price_rs_qtl" and x[k] is not None for k in x):
                out.append(x)
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(res)
    return out


# ── 1. get_price: any commodity ──────────────────────────────────────────────
def test_get_price_any_commodity_from_live_rows():
    res = mt.tool_get_price("Cauliflower", "Amritsar")
    assert res["available"] and not res["core_crop"] and res["forecast_available"] is False
    assert res["prices"][0]["price_rs_qtl"] == 2950.0 and res["prices"][0]["market"] == "Rayya APMC"
    assert "only our 4 crops" in res["note"] or "cover only" in res["note"]
    for p in res["prices"]:
        assert p["source"] == "live" and p["date"] == "2026-12-02"


@pytest.mark.parametrize("word", ["gobhi", "phool gobhi", "फूलगोभी", "ਫੁੱਲ ਗੋਭੀ", "cauliflower"])
def test_commodity_words(word):
    assert mt.find_commodity(f"{word} ka bhav") == "Cauliflower"


def test_cabbage_is_not_cauliflower_and_our_crops_are_not_commodities():
    assert mt.find_commodity("patta gobhi ka rate") == "Cabbage"
    assert mt.find_commodity("ਝੋਨੇ ਦਾ ਭਾਅ") == "Paddy"
    assert mt.find_commodity("aloo ka bhav") is None


def test_get_price_our_crop_has_source_and_date_and_forecast():
    res = mt.tool_get_price("onion", "Amritsar")
    assert res["core_crop"] and res["forecast_available"] and res["live_today"]
    assert res["prices"][0]["price_rs_qtl"] == 4020.0
    for row in _priced_rows(res):
        assert row.get("date") and row.get("source")


def test_get_price_not_reported_lists_what_is():
    res = mt.tool_get_price("Paddy", "Amritsar")
    assert res["available"] is False and "Cauliflower" in res["reported_today"]


@pytest.mark.parametrize("lang,msg,word", [
    ("en", "gobhi ka bhav amritsar", "Cauliflower"),
    ("hi", "अमृतसर में फूलगोभी का भाव", "फूलगोभी"),
    ("pa", "ਅੰਮ੍ਰਿਤਸਰ ਵਿੱਚ ਫੁੱਲ ਗੋਭੀ ਦਾ ਭਾਅ", "ਫੁੱਲ ਗੋਭੀ"),
])
def test_chat_answers_any_commodity_price_and_says_no_forecast(lang, msg, word):
    r = ask(msg, lang)
    assert r["provider"] == "offline" and "get_price" in r["tools_used"]
    assert "₹2,950" in r["reply"] and word in r["reply"]
    assert {"en": "forecasts", "hi": "अनुमान", "pa": "ਅੰਦਾਜ਼ਾ"}[lang] in r["reply"]


def test_commodity_not_traded_today_keeps_the_polite_scope_reply():
    r = ask("garlic price in Amritsar", "en")
    assert r["provider"] == "scope" and "not supported yet" in r["reply"]


def test_selling_advice_for_other_commodities_stays_out_of_scope():
    r = ask("where should I sell gobhi", "en")
    assert r["provider"] == "scope"


# ── 2. compare_mandis ────────────────────────────────────────────────────────
def test_compare_nearby_has_price_date_source_distance_and_one_highest():
    res = mt.tool_compare_mandis("Onion", "nearby", "Amritsar")
    rows = res["rows"]
    assert rows[0]["mandi"] == "Amritsar" and rows[0]["distance_km"] == 0 and len(rows) == mt.NEARBY_COUNT
    assert all(r["distance_km"] is not None for r in rows)
    assert sum(r["highest"] for r in rows) == 1
    for r in rows:
        if r["price_rs_qtl"] is not None:
            assert r["date"] and r["source"] in ("live", "last_reported")
    # live prices beat old "last reported" ones: Amritsar is the only live onion row in the fixtures
    assert res["highest"]["mandi"] == "Amritsar" and res["highest"]["source"] == "live"


def test_compare_two_named_mandis_and_error_for_one():
    res = mt.tool_compare_mandis("Onion", ["Ludhiana", "Jalandhar"], "Amritsar")
    assert [r["mandi"] for r in res["rows"]] == ["Ludhiana", "Jalandhar"]
    assert "error" in mt.tool_compare_mandis("Onion", ["Ludhiana"])


@pytest.mark.parametrize("lang,msg", [
    ("en", "compare onion price in nearby mandis"),
    ("hi", "आस पास की मंडियों में प्याज का भाव"),
    ("pa", "ਨੇੜੇ ਦੀਆਂ ਮੰਡੀਆਂ ਵਿੱਚ ਪਿਆਜ਼ ਦਾ ਭਾਅ"),
])
def test_compare_nearby_reply_and_bars_card(lang, msg):
    r = ask(msg, lang)
    assert r["tools_used"] == ["compare_mandis"]
    assert "₹4,020" in r["reply"] and "km" in r["reply"]
    card = r["card"]
    assert card["type"] == "compare" and len(card["rows"]) >= 2
    assert sum(x["highest"] for x in card["rows"]) == 1
    assert all(x["date_label"] and x["src_label"] for x in card["rows"])


# ── 3. price_trend ───────────────────────────────────────────────────────────
def test_trend_week_month_and_same_week_last_year(real_history):
    res = pt.tool_get_price_trend("Onion", "Amritsar")
    assert res["latest"] == {"date": "2026-11-28", "price_rs_qtl": 2700.0}
    assert res["week"]["date"] == "2026-11-21" and res["week"]["change_rs_qtl"] == 200.0
    assert res["week"]["change_pct"] == 8.0 and res["week"]["arrow"] == "↑"
    assert res["month"]["change_rs_qtl"] == -300.0 and res["month"]["direction"] == "down"
    ly = res["same_week_last_year"]
    assert (ly["from"], ly["to"], ly["days"], ly["price_rs_qtl"]) == ("2025-11-29", "2025-12-05", 3, 1100.0)
    assert res["arrow"] == "↑" and "real_history.csv" in res["source"]
    assert all(p["price_rs_qtl"] != 9999 for p in res["series"])   # synthetic rows are never used


def test_trend_falls_back_to_the_market_file():
    res = pt.tool_get_price_trend("Onion", "Amritsar")         # conftest: no real_history.csv
    assert res["available"] and "real_history_markets.csv" in res["source"]


@pytest.mark.parametrize("lang,msg,words", [
    ("en", "onion price going up or down in amritsar", ["₹200 up (8%) since last week", "₹300 down (10%)"]),
    ("hi", "अमृतसर में प्याज का भाव बढ़ रहा है या गिर रहा है", ["पिछले हफ्ते से ₹200 बढ़ा (8%)"]),
    ("pa", "ਅੰਮ੍ਰਿਤਸਰ ਵਿੱਚ ਪਿਆਜ਼ ਦਾ ਭਾਅ ਵਧ ਰਿਹਾ ਹੈ ਜਾਂ ਘੱਟ", ["ਪਿਛਲੇ ਹਫ਼ਤੇ ਤੋਂ ₹200 ਵਧਿਆ (8%)"]),
])
def test_trend_in_simple_words_with_arrow_card(real_history, lang, msg, words):
    r = ask(msg, lang)
    for w in words:
        assert w in r["reply"], r["reply"]
    assert "₹2,700" in r["reply"] and "↑" in r["reply"]
    card = r["card"]
    assert card["type"] == "trend" and card["arrow"] == "↑" and len(card["points"]) >= 2
    assert [c["arrow"] for c in card["changes"]] == ["↑", "↓", "↑"]


def test_trend_for_other_commodities_is_honest():
    assert "error" in pt.tool_get_price_trend("Cauliflower", "Amritsar")


# ── 4. mandi_info ────────────────────────────────────────────────────────────
def test_mandi_info_lists_district_markets_and_no_timings():
    res = mt.tool_get_mandi_info("Amritsar")
    names = [m["market"] for m in res["markets"]]
    assert "Rayya APMC" in names and "Majitha APMC" in names and "Majitha" not in names   # one per market
    assert all(m["last_trade_date"] and m["crops"] for m in res["markets"])
    assert res["timings_available"] is False and res["holidays_available"] is False
    assert "not in our data" in res["note"]


@pytest.mark.parametrize("lang,msg,honest", [
    ("en", "Amritsar district mein kaun si mandiyan hai", "not in our data"),
    ("hi", "अमृतसर जिले में कौन कौन सी मंडी है", "हमारे डेटा में नहीं"),
    ("pa", "ਅੰਮ੍ਰਿਤਸਰ ਜ਼ਿਲ੍ਹੇ ਵਿੱਚ ਕਿਹੜੀਆਂ ਮੰਡੀਆਂ ਹਨ", "ਸਾਡੇ ਡਾਟੇ ਵਿੱਚ ਨਹੀਂ"),
])
def test_mandi_info_reply(lang, msg, honest):
    r = ask(msg, lang)
    assert "get_mandi_info" in r["tools_used"]
    assert "Rayya APMC" in r["reply"] and honest in r["reply"]


def test_timing_question_never_guesses_hours():
    r = ask("Amritsar mandi kab khulti hai", "en")
    assert "don't have mandi opening times" in r["reply"] and "Rayya APMC" in r["reply"]
    import re
    assert not re.search(r"\b\d{1,2}(:\d\d)?\s*(am|pm|baje)\b", r["reply"].lower())


# ── 5. Routing and registry ──────────────────────────────────────────────────
@pytest.mark.parametrize("msg,intent,sub", [
    ("compare onion price in nearby mandis", "compare", "nearby"),
    ("aas paas ki mandiyon mein pyaz ka rate", "compare", "nearby"),
    ("सब मंडियों में आलू का भाव", "compare", "all"),
    ("Amritsar district mein kaun si mandiyan hai", "mandi_info", "list"),
    ("aloo ki nearest mandi", "mandi_info", "nearest"),
    ("sabse nazdeek mandi kaunsi hai", "mandi_info", "nearest"),
])
def test_routing(msg, intent, sub):
    f = ir.understand(msg, [], "en")
    assert (f["intent"], f["sub"]) == (intent, sub)


def test_registered_for_gemini_and_offline():
    names = [d["function"]["name"] for d in chat_engine.TOOL_DEFS]
    for n in ("get_mandi_overview", "get_price", "compare_mandis", "get_price_trend", "get_mandi_info"):
        assert n in names and n in chat_engine.TOOL_FN
    assert chat_engine.TOOL_FN["get_price"]("Cauliflower", "Amritsar")["available"]
    assert "16. MORE MARKET TOOLS" in chat_engine.SYSTEM_PROMPT


def test_llm_may_call_get_price_for_any_commodity():
    import llm_provider
    res = llm_provider.execute_tool("get_price", {"crop": "Cauliflower", "mandi": "Amritsar"}, chat_engine.TOOL_FN)
    assert res["available"] and res["prices"][0]["price_rs_qtl"] == 2950.0
    res = llm_provider.execute_tool("get_price_forecast", {"crop": "Cauliflower", "mandi": "Amritsar"}, chat_engine.TOOL_FN)
    assert "not supported yet" in res["error"]                  # forecasts stay limited to our 4 crops


def test_reported_prices_never_get_the_forecast_note():
    from lang_data import t
    reply = "Onion: highest ₹4,020/qtl at Amritsar.\n" + t("en", "disclaimer")
    out = chat_engine._drop_forecast_note(reply, [{"tool": "compare_mandis"}], "en")
    assert "forecast estimate" not in out
