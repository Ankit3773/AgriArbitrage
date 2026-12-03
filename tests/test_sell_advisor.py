"""
Selling advice (2026-12-03): ONE recommendation with the money amount, the local option and one "why" line.
cost_model.py (vehicle tiers, trip costs, transport quote), sell_advisor.py (best sale, sell or wait, split),
weather_alert.py (rain line), sale_text.py (words) and the "sale" card.

Every expected number below is worked out by hand from the cost model:
  freight / qtl = billed qtl x 0.22 x km / qty      fee = 2 % of price      loading = Rs 15 / qtl
  transit loss  = price x ICAR-CIPHET % (Tomato 3.01, Onion 1.28, Potato 1.06, Wheat 0.18), only if km > 0
  holding       = store_per_day x days (Tomato 7, Onion 3.5, Potato 2.5, Wheat 1.5)
  storage loss  = price x %/day x days (Tomato 1, Onion 0.2, Potato 0.1, Wheat 0.02)
  net / qtl = price - all of the above;  total = net x qty
"""
import pytest

import cost_model
import sell_advisor
from conftest import RAIN, SALE_ROWS, ask


def row(mandi, market, kind, price, km, days_old=0, source="live", date="2026-12-02"):
    return {"mandi": mandi, "market": market, "kind": kind, "price": price, "date": date, "source": source,
            "days_old": days_old, "km": km}


WHEAT_AMRITSAR = [row("Amritsar", "Majitha APMC", "local", 2500, 0), row("Ludhiana", "Khanna APMC", "nearby", 2600, 141),
                  row("Delhi", "Azadpur APMC", "nearby", 2700, 450)]
TOMATO_AMRITSAR = [row("Amritsar", "Rayya APMC", "local", 655, 0), row("Jalandhar", "Jalandhar APMC", "nearby", 1200, 82),
                   row("Delhi", "Azadpur APMC", "nearby", 1500, 450)]
POTATO_JALANDHAR = [row("Jalandhar", "Jalandhar APMC", "local", 1000, 0), row("Ludhiana", "Ludhiana APMC", "nearby", 1100, 61),
                    row("Delhi", "Azadpur APMC", "nearby", 1400, 375)]


@pytest.fixture
def prices():
    SALE_ROWS[("Wheat", "Amritsar")] = WHEAT_AMRITSAR
    SALE_ROWS[("Tomato", "Amritsar")] = TOMATO_AMRITSAR
    SALE_ROWS[("Potato", "Jalandhar")] = POTATO_JALANDHAR


@pytest.fixture
def forecast(monkeypatch):
    """Model forecast (3 days ahead) per (crop, mandi); MAPE 13.63 % (the real Ridge 3-day error)."""
    table = {}

    def fc(crop, mandi):
        p = table.get((crop, mandi))
        return {"forecast_price_rs_qtl": p, "days_ahead": 3} if p else None
    monkeypatch.setattr(sell_advisor, "_forecast", fc)
    monkeypatch.setattr(sell_advisor, "model_error", lambda horizon=3: {
        "mape_pct": 13.63, "model": "Ridge (tuned)", "horizon_days": 3, "source": "test"})
    return table


# ── Vehicle tiers ────────────────────────────────────────────────────────────
@pytest.mark.parametrize("qty,billed,vehicles", [
    (10, 10, {"mini": 1}),
    (3, 10, {"mini": 1}),                       # a part load still pays the whole vehicle
    (12, 20, {"mini": 2}),
    (50, 50, {"tempo": 2}),
    (100, 100, {"mini": 1, "truck": 1}),
    (160, 160, {"big_truck": 1}),
    (1000, 1000, {"truck": 4, "big_truck": 4}),
])
def test_vehicle_plan(qty, billed, vehicles):
    plan = cost_model.vehicle_plan(qty)
    assert plan["billed_qtl"] == billed
    assert {v["vehicle"]: v["count"] for v in plan["vehicles"]} == vehicles


def test_trip_costs_by_hand():
    c = cost_model.trip_costs("Tomato", 1500, 10, 450)
    assert (c["freight_rs_qtl"], c["fee_rs_qtl"], c["loading_rs_qtl"], c["transit_loss_rs_qtl"]) == (99.0, 30.0, 15.0, 45.15)
    assert c["net_rs_qtl"] == 1310.85 and c["net_total_rs"] == 13108.5
    local = cost_model.trip_costs("Tomato", 655, 10, 0)       # selling at home: no freight, no transit loss
    assert (local["freight_rs_qtl"], local["transit_loss_rs_qtl"], local["net_rs_qtl"]) == (0.0, 0.0, 626.9)
    wait = cost_model.trip_costs("Tomato", 900, 10, 0, wait_days=3)
    assert (wait["holding_rs_qtl"], wait["storage_loss_rs_qtl"], wait["net_rs_qtl"]) == (21.0, 27.0, 819.0)


# ── 1. Best sale: the three hand-calculated examples ─────────────────────────
def test_100_qtl_wheat_amritsar(prices):
    res = sell_advisor.tool_get_best_sale("Wheat", 100, "Amritsar")
    by = {o["mandi"]: o for o in res["options"]}
    assert by["Amritsar"]["net_rs_qtl"] == 2435.0 and by["Amritsar"]["net_total_rs"] == 243500.0
    assert by["Ludhiana"]["freight_rs_qtl"] == 31.02 and by["Ludhiana"]["transit_loss_rs_qtl"] == 4.68
    assert by["Ludhiana"]["net_rs_qtl"] == 2497.3 and by["Ludhiana"]["net_total_rs"] == 249730.0
    assert by["Delhi"]["freight_rs_qtl"] == 99.0 and by["Delhi"]["fee_rs_qtl"] == 54.0
    assert by["Delhi"]["net_rs_qtl"] == 2527.14 and by["Delhi"]["net_total_rs"] == 252714.0
    assert res["best"]["mandi"] == "Delhi" and res["local"]["mandi"] == "Amritsar"
    assert res["gain_over_local_rs"] == 9214.0
    assert res["best"]["vehicle_plan"]["billed_qtl"] == 100.0
    assert res["msp"]["msp_rs_qtl"] == 2585


def test_10_qtl_tomato_amritsar(prices):
    res = sell_advisor.tool_get_best_sale("Tomato", 10, "Amritsar")
    by = {o["mandi"]: o for o in res["options"]}
    assert by["Amritsar"]["net_total_rs"] == 6269.0
    assert (by["Jalandhar"]["freight_rs_qtl"], by["Jalandhar"]["transit_loss_rs_qtl"]) == (18.04, 36.12)
    assert by["Jalandhar"]["net_rs_qtl"] == 1106.84 and by["Jalandhar"]["net_total_rs"] == 11068.4
    assert by["Delhi"]["net_rs_qtl"] == 1310.85 and by["Delhi"]["net_total_rs"] == 13108.5
    assert res["best"]["mandi"] == "Delhi" and res["gain_over_local_rs"] == 6839.5


def test_50_qtl_potato_jalandhar(prices):
    res = sell_advisor.tool_get_best_sale("Potato", 50, "Jalandhar")
    by = {o["mandi"]: o for o in res["options"]}
    assert by["Jalandhar"]["net_rs_qtl"] == 965.0 and by["Jalandhar"]["net_total_rs"] == 48250.0
    assert (by["Ludhiana"]["freight_rs_qtl"], by["Ludhiana"]["transit_loss_rs_qtl"]) == (13.42, 11.66)
    assert by["Ludhiana"]["net_rs_qtl"] == 1037.92 and by["Ludhiana"]["net_total_rs"] == 51896.0
    assert (by["Delhi"]["freight_rs_qtl"], by["Delhi"]["transit_loss_rs_qtl"]) == (82.5, 14.84)
    assert by["Delhi"]["net_rs_qtl"] == 1259.66 and by["Delhi"]["net_total_rs"] == 62983.0
    assert [v["vehicle"] for v in res["best"]["vehicle_plan"]["vehicles"]] == ["tempo"]


def test_old_prices_are_not_used_but_the_local_one_is_still_shown():
    SALE_ROWS[("Wheat", "Amritsar")] = [
        row("Amritsar", "Majitha APMC", "local", 2590, 0, days_old=191, source="last", date="2026-05-25"),
        row("Delhi", "Azadpur APMC", "nearby", 2700, 450)]
    res = sell_advisor.tool_get_best_sale("Wheat", 100, "Amritsar")
    assert res["best"]["mandi"] == "Delhi" and res["local"] is None
    assert res["local_last_reported"] == {"market": "Majitha APMC", "price_rs_qtl": 2590, "date": "2026-05-25"}
    r = ask("100 quintal gehun amritsar se kahan bechun")
    assert "₹2,52,714" in r["reply"]
    assert "no Amritsar price in the last 14 days" in r["reply"] and "₹2,590" in r["reply"]


# ── The reply: ONE recommendation, amount, local, then the reason ────────────
@pytest.mark.parametrize("lang,msg,words", [
    ("en", "100 quintal gehun amritsar se kahan bechun", ["Best: Delhi", "Locally:", "Why:"]),
    ("hi", "अमृतसर से 100 क्विंटल गेहूं कहाँ बेचूं", ["सबसे अच्छा: दिल्ली", "मिलेंगे", "लोकल में", "क्यों:"]),
    ("pa", "ਅੰਮ੍ਰਿਤਸਰ ਤੋਂ 100 ਕੁਇੰਟਲ ਕਣਕ ਕਿੱਥੇ ਵੇਚਾਂ", ["ਸਭ ਤੋਂ ਵਧੀਆ: ਦਿੱਲੀ", "ਮਿਲਣਗੇ", "ਲੋਕਲ ਵਿੱਚ", "ਕਿਉਂ:"]),
])
def test_where_to_sell_reply(prices, lang, msg, words):
    r = ask(msg, lang)
    assert r["provider"] == "offline" and r["tools_used"] == ["get_best_sale"]
    head = r["reply"].splitlines()[0]
    assert "₹2,52,714" in head and "₹2,527.14" in head        # total and per quintal, first line
    assert "₹2,43,500" in head                                  # the local option, also first line
    assert all(w in r["reply"] for w in words)
    why = r["reply"].splitlines()[1]
    assert "₹9,214" in why and "₹3,016" not in why              # gain over local, from the tool
    assert "₹2,585" in r["reply"]                               # wheat MSP line


def test_quantity_not_given_uses_10_and_says_so(prices):
    r = ask("tamatar amritsar se kahan bechun")
    assert "₹13,108" in r["reply"] and "₹6,269" in r["reply"]
    assert "Worked out for 10 quintal" in r["reply"]


def test_named_target_gives_that_mandi(prices):
    r = ask("Delhi le jaun to kitna milega? tamatar 10 quintal amritsar se")
    assert r["reply"].startswith("💰 **Delhi: you get about ₹13,108")
    assert "₹6,840 more than selling locally" in r["reply"]      # 13,108.50 - 6,269
    assert "Locally: ₹6,269" in r["reply"]


def test_named_target_that_is_not_best_also_names_the_best(prices):
    SALE_ROWS[("Tomato", "Amritsar")] = TOMATO_AMRITSAR + [row("Chandigarh", "Chandigarh APMC", "nearby", 1100, 230)]
    r = ask("Chandigarh le jaun to kitna milega? tamatar 10 quintal amritsar se")
    # 1100 - 50.60 freight - 22 fee - 15 loading - 33.11 transit = 979.29 -> 9,792.90
    assert r["reply"].startswith("💰 **Chandigarh: you get about ₹9,793")
    assert "Best today: Delhi, about ₹13,108" in r["reply"]


def test_local_is_best_when_trips_cost_more():
    SALE_ROWS[("Onion", "Amritsar")] = [row("Amritsar", "Rayya APMC", "local", 4020, 0),
                                        row("Delhi", "Azadpur APMC", "nearby", 4100, 450)]
    r = ask("10 quintal pyaz amritsar se kahan bechun")
    # local 4020 - 80.40 - 15 = 3924.60; Delhi 4100 - 99 - 82 - 15 - 52.48 = 3851.52
    assert r["reply"].startswith("✅ **Best: sell locally at Rayya APMC")
    assert "₹39,246" in r["reply"] and "₹731 less" in r["reply"]


# ── The card ─────────────────────────────────────────────────────────────────
def test_sale_card_amount_why_and_breakdown(prices):
    r = ask("10 quintal tamatar amritsar se kahan bechun")
    c = r["card"]
    assert c["type"] == "sale" and c["mode"] == "best"
    assert c["amount_inr"] == "₹13,108" and c["amount"] == 13108.5
    assert c["why"].startswith("Why:") and "₹6,840" in c["why"]
    assert "₹6,269" in c["local"]
    rows = {x["label"].split(" (")[0]: x["value"] for x in c["breakdown"]}
    assert rows["Price"] == "₹1,500" and rows["Freight"] == "− ₹99" and rows["Mandi fee 2%"] == "− ₹30"
    assert rows["Loading"] == "− ₹15" and rows["Transit loss"] == "− ₹45.15"
    assert rows["In hand per qtl"] == "₹1,310.85" and c["breakdown"][-1]["value"] == "₹13,108"
    assert "mini truck" in c["breakdown"][1]["label"]
    assert c["assumptions"] and "0.22" in c["assumptions"][0]
    assert c["estimate"] == ""                                 # today's prices, not a forecast
    assert "13,108" in c["summary"]


# ── 2. Sell or wait ──────────────────────────────────────────────────────────
def test_wait_when_the_gain_beats_the_model_error(prices, forecast):
    SALE_ROWS[("Tomato", "Amritsar")] = TOMATO_AMRITSAR[:1]           # only the local market
    forecast[("Tomato", "Amritsar")] = 900
    res = sell_advisor.tool_get_sell_or_wait("Tomato", 10, "Amritsar", 3)
    # today 6,269; wait: 900 - 18 fee - 15 loading - 21 holding - 27 storage loss = 819 -> 8,190
    assert res["wait"]["net_rs_qtl"] == 819.0 and res["gain_rs"] == 1921.0
    assert res["risk_rs"] == 1226.7                                   # 13.63 % of 900 x 10
    assert res["price_range_rs_qtl"] == [777.33, 1022.67]
    assert res["decision"] == "wait"
    r = ask("abhi bechun ya 3 din rukun? tamatar 10 quintal amritsar")
    assert r["reply"].startswith("⏳ **Wait 3 days: model estimate about ₹8,190")
    assert "±13.63%" in r["reply"] and "₹777.33–₹1,022.67" in r["reply"]
    assert r["card"]["mode"] == "wait" and "13.63" in r["card"]["estimate"]
    assert any("Storage loss" in x["label"] for x in r["card"]["breakdown"])


def test_rain_makes_a_small_wait_gain_not_worth_it(prices, forecast):
    SALE_ROWS[("Tomato", "Amritsar")] = TOMATO_AMRITSAR[:1]
    forecast[("Tomato", "Amritsar")] = 900
    RAIN["Amritsar"] = {"mandi": "Amritsar", "rain_mm_total": 22.0, "max_prob_pct": 85, "rain_expected": True}
    res = sell_advisor.tool_get_sell_or_wait("Tomato", 10, "Amritsar", 3)
    assert res["decision"] == "sell_now" and res["reason"] == "gain_within_error"   # 1,921 < 2 x 1,226.70
    r = ask("abhi bechun ya 3 din rukun? tamatar 10 quintal amritsar")
    assert r["reply"].startswith("✅ **Sell now")
    assert "Rain likely at Amritsar" in r["reply"] and "85%" in r["reply"]
    assert "mm" not in r["reply"]


def test_waiting_loses(prices, forecast):
    SALE_ROWS[("Tomato", "Amritsar")] = TOMATO_AMRITSAR[:1]
    forecast[("Tomato", "Amritsar")] = 650
    res = sell_advisor.tool_get_sell_or_wait("Tomato", 10, "Amritsar", 3)
    # 650 - 13 - 15 - 21 - 19.50 = 581.50 -> 5,815 vs 6,269 today
    assert res["gain_rs"] == -454.0 and res["reason"] == "wait_loses"
    r = ask("abhi bechun ya 3 din rukun? tamatar 10 quintal amritsar")
    assert "₹454 less" in r["reply"]


@pytest.mark.parametrize("lang,msg,word", [
    ("en", "abhi bechun ya 1 hafta rukun, tamatar 10 quintal amritsar", "7 days"),
    ("hi", "अभी बेचूं या एक हफ्ता रुकूं? टमाटर 10 क्विंटल अमृतसर", "7 दिन"),
    ("pa", "ਹੁਣੇ ਵੇਚਾਂ ਜਾਂ ਇੱਕ ਹਫ਼ਤਾ ਰੁਕਾਂ, ਟਮਾਟਰ 10 ਕੁਇੰਟਲ ਅੰਮ੍ਰਿਤਸਰ", "7 ਦਿਨ"),
])
def test_no_7_day_forecast_gives_the_break_even(prices, forecast, lang, msg, word):
    forecast[("Tomato", "Delhi")] = 1600                              # a 3-day forecast only
    r = ask(msg, lang)
    res = next(x["result"] for x in r["tool_results"] if x["tool"] == "get_sell_or_wait")
    # the best today is Delhi (1,500): holding 7 x 7 = 49 + storage loss 1% x 1,500 x 7 = 105 -> 154/qtl
    assert res["days"] == 7 and res["reason"] == "no_forecast" and res["break_even_rise_rs_qtl"] == 154.0
    assert "₹154" in r["reply"] and "₹1,540" in r["reply"] and word in r["reply"]
    assert "₹13,108" in r["reply"].splitlines()[0]


# ── 3. Split sale ────────────────────────────────────────────────────────────
def test_split_sale_by_hand(prices, forecast):
    SALE_ROWS[("Tomato", "Amritsar")] = TOMATO_AMRITSAR[:1]
    forecast[("Tomato", "Amritsar")] = 900
    res = sell_advisor.tool_get_split_sale("Tomato", 10, "Amritsar", 3)
    p = res["plans"]
    assert p["all_now"]["total_rs"] == 6269.0
    assert p["half_half"]["total_rs"] == 7229.5 and p["half_half"]["risk_rs"] == 613.35     # 3,134.50 + 4,095
    assert p["all_later"]["total_rs"] == 8190.0 and p["all_later"]["risk_rs"] == 1226.7
    assert res["decision"] == "all_later"                       # 1,921 - 1,226.70 beats 960.50 - 613.35
    r = ask("aadha abhi aadha baad mein bechun? tamatar 10 quintal amritsar")
    assert r["tools_used"] == ["get_split_sale"]
    assert "₹6,269" in r["reply"] and "₹7,230" in r["reply"] and "₹8,190" in r["reply"]


def test_split_without_forecast_sells_all_now(prices, forecast):
    r = ask("aadha abhi aadha baad mein bechun? 50 quintal aloo jalandhar")
    assert r["reply"].startswith("✅ **Sell all 50 quintal now: Delhi, about ₹62,983.** Locally: ₹48,250")
    assert "only 3 days ahead" in r["reply"]


# ── 4. Transport quote ───────────────────────────────────────────────────────
def test_transport_quote_by_hand():
    q = cost_model.tool_transport_quote(50, "Amritsar", "Delhi")
    assert q["distance_km"] == 450 and q["freight_total_rs"] == 4950.0 and q["freight_rs_qtl"] == 99.0
    assert q["vehicle_plan"]["vehicles"] == [{"vehicle": "tempo", "capacity_qtl": 25, "count": 2}]
    q12 = cost_model.tool_transport_quote(12, "Amritsar", "Delhi")    # 2 mini trucks, 20 qtl billed
    assert q12["freight_total_rs"] == 1980.0 and q12["freight_rs_qtl"] == 165.0
    assert q["assumptions"]
    assert "error" in cost_model.tool_transport_quote(10, "Amritsar", "Mumbai")
    assert "error" in cost_model.tool_transport_quote(0, "Amritsar", "Delhi")


@pytest.mark.parametrize("lang,msg,words", [
    ("en", "50 quintal ke liye kaunsi gaadi lagegi Delhi tak", ["2× tempo", "₹4,950", "₹99", "Assumed"]),
    ("hi", "50 क्विंटल के लिए दिल्ली तक कौन सी गाड़ी लगेगी", ["2× टेम्पो", "₹4,950", "मान लिया"]),
    ("pa", "50 ਕੁਇੰਟਲ ਲਈ ਦਿੱਲੀ ਤੱਕ ਕਿਹੜੀ ਗੱਡੀ ਲੱਗੇਗੀ", ["2× ਟੈਂਪੂ", "₹4,950", "ਮੰਨਿਆ"]),
])
def test_vehicle_question(lang, msg, words):
    r = ask(msg, lang)
    assert "get_transport_quote" in r["tools_used"]
    assert all(w in r["reply"] for w in words), r["reply"]
    assert "tata" not in r["reply"].lower() and "tonne" not in r["reply"].lower()


# ── 5. Weather ───────────────────────────────────────────────────────────────
def test_rain_line_only_for_perishables(prices):
    RAIN["Amritsar"] = {"mandi": "Amritsar", "rain_mm_total": 12.0, "max_prob_pct": 70, "rain_expected": True}
    tom = ask("10 quintal tamatar amritsar se kahan bechun")
    assert "🌧️" in tom["reply"]
    wheat = ask("100 quintal gehun amritsar se kahan bechun")
    assert "🌧️" not in wheat["reply"]


def test_no_rain_or_no_forecast_adds_nothing(prices):
    assert "🌧️" not in ask("10 quintal tamatar amritsar se kahan bechun")["reply"]


# ── Routing and fallbacks ────────────────────────────────────────────────────
def test_gemini_configured_selling_stays_deterministic(prices, monkeypatch):
    import llm_provider
    monkeypatch.setenv("DEMO_MODE", "0")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("SELL_ADVICE_LLM", raising=False)
    monkeypatch.setattr(llm_provider, "_sdk_available", lambda module: True)
    calls = []
    monkeypatch.setattr(llm_provider, "_ATTEMPTS", {"gemini": lambda *a: calls.append(1)})
    r = ask("100 quintal gehun amritsar se kahan bechun")
    assert calls == [] and r["provider"] == "offline" and "₹2,52,714" in r["reply"]


def test_no_recent_price_anywhere_uses_the_older_answer():
    r = ask("10 quintal aloo amritsar se kahan bechun")                # SALE_ROWS empty
    assert "get_best_sale" not in r["tools_used"] and r["reply"].strip()


@pytest.mark.parametrize("msg,days", [("3 din rukun", 3), ("ek hafta rukun", 7), ("15 din", 15), ("do hafte", 15),
                                      ("एक हफ्ता रुकूं", 7), ("ਇੱਕ ਹਫ਼ਤਾ ਰੁਕਾਂ", 7), ("abhi bechun", None)])
def test_wait_days(msg, days):
    assert sell_advisor.wait_days(msg) == days


def test_model_error_reads_the_results_table():
    err = sell_advisor.model_error(3)
    assert err and err["mape_pct"] > 0 and err["source"].startswith("results/")
