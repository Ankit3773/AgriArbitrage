"""
Live "sell today" recommendation (live_sell.py) with a mocked Agmarknet API:
some mandis present, none present, API down / partly down. The ranking math is
checked against a hand calculation, and the offline chat + card in en/hi/pa.
"""
import pytest

import chat_engine
import live_prices
import live_sell
from conftest import ask
from config import DISTANCES_KM

TODAY = "27/11/2026"
QUERY = "Mere paas 10 quintal pyaaz hai Amritsar mein, aaj kahan bechun?"


def row(mandi, market, district, lo, hi, modal, main=False):
    return {"mandi": mandi, "market": market, "district": district, "state": "x", "variety": "Onion",
            "min_price_rs_qtl": lo, "max_price_rs_qtl": hi, "modal_price_rs_qtl": modal,
            "arrival_date": TODAY, "main_market": main}


SOME = {
    "crop": "Onion", "mandi": None, "available": True, "api_ok": True, "arrival_date": TODAY,
    "source": "Agmarknet (data.gov.in)", "failed_states": [],
    "prices": [
        # Ludhiana has two district sub-markets: the higher modal (Sahnewal) is its best option.
        row("Ludhiana", "Khanna APMC", "Ludhiana", 3800, 4000, 4000),
        row("Ludhiana", "Sahnewal APMC", "Ludhiana", 4200, 4500, 4500),
        row("Delhi", "APMC Keshopur", "Delhi", 2700, 4700, 4300, main=True),
        row("Jaipur", "Bassi APMC", "Jaipur", 3200, 3600, 3400),
    ],
    "mandis_without_data": ["Amritsar", "Jalandhar", "Phagwara", "Chandigarh"],
}
NONE = {"crop": "Onion", "mandi": None, "available": False, "api_ok": True, "arrival_date": None,
        "prices": [], "failed_states": [], "message": "No live price for Onion in any supported mandi today.",
        "mandis_without_data": ["Amritsar", "Jalandhar", "Ludhiana", "Phagwara", "Delhi", "Chandigarh", "Jaipur"]}
DOWN = {"crop": "Onion", "mandi": None, "available": False, "api_ok": False, "arrival_date": None,
        "prices": [], "failed_states": ["Punjab", "Delhi", "NCT of Delhi", "Rajasthan", "Chandigarh"],
        "message": "The Agmarknet live price service is not reachable right now (ReadTimeout).",
        "mandis_without_data": ["Amritsar", "Jalandhar", "Ludhiana", "Phagwara", "Delhi", "Chandigarh", "Jaipur"]}


@pytest.fixture
def live(monkeypatch):
    """Stub the Agmarknet call with the given payload and use the static config.py distance table."""
    monkeypatch.setattr(live_sell, "get_distance_km",
                        lambda o, d, use_osrm=False: DISTANCES_KM[o][d])

    def use(payload):
        monkeypatch.setattr(live_prices, "get_live_mandi_prices", lambda crop, mandi=None: payload)
    return use


def test_ranking_matches_hand_calculation(live):
    live(SOME)
    r = live_sell.tool_get_live_sell_options("Onion", "Amritsar", 10)
    assert r["live_available"] is True
    assert r["arrival_date"] == TODAY
    assert r["label"] == f"Based on today's real Agmarknet prices ({TODAY})"

    # Hand calculation from Amritsar (freight 0.22 Rs/qtl/km, fee 2 %, loading 15, no holding,
    # onion spoilage in transit 1.28 % = ICAR-CIPHET transport 0.51 + wholesaler 0.77, crop_costs.py):
    # Ludhiana 141 km: 4500 - 31.02 - 90 - 15 - 57.60 = 4306.38
    # Delhi    450 km: 4300 - 99.00 - 86 - 15 - 55.04 = 4044.96
    # Jaipur   640 km: 3400 - 140.80 - 68 - 15 - 43.52 = 3132.68
    assert [o["mandi"] for o in r["options"]] == ["Ludhiana", "Delhi", "Jaipur"]
    assert [o["net_per_qtl"] for o in r["options"]] == [4306.38, 4044.96, 3132.68]
    best = r["best"]
    assert best["market"] == "Sahnewal APMC"
    assert best["display_name"] == "Sahnewal APMC (Ludhiana district)"
    assert (best["transport_cost"], best["mandi_fee"], best["loading_cost"], best["spoilage_cost"]) == (31.02, 90.0, 15.0, 57.6)
    assert best["days_held"] == 0
    assert (best["range_min_rs_qtl"], best["range_max_rs_qtl"]) == (3800, 4500)
    assert best["markets_count"] == 2
    assert r["total_for_quantity_rs"] == pytest.approx(43063.8)
    assert len(r["top3"]) == 3
    assert r["mandis_without_data"] == ["Amritsar", "Jalandhar", "Phagwara", "Chandigarh"]
    assert r["mandis_not_reached"] == []


def test_net_uses_profit_calculator_formula(live):
    live(SOME)
    from crop_costs import calculate_net_profit
    pc = calculate_net_profit("Onion", "Amritsar", "Delhi", 0, 4300, distance_km=450, days_held=0)
    delhi = next(o for o in live_sell.tool_get_live_sell_options("Onion")["options"] if o["mandi"] == "Delhi")
    assert delhi["net_per_qtl"] == pytest.approx(pc["net_profit_per_qtl"])  # days_held=0 -> no holding
    assert delhi["spoilage_cost"] == pc["shrinkage_loss"] == 55.04
    assert delhi["transport_cost"] == pc["freight_cost"]


def test_gap_check_flags_more_than_30_percent(live):
    live(SOME)
    r = live_sell.tool_get_live_sell_options("Onion", "Amritsar", 10)
    by = {o["mandi"]: o for o in r["options"]}
    # Fixture forecasts: Delhi 1725.19, Ludhiana 4000.0, Jaipur 3400.0
    assert by["Delhi"]["gap_pct"] == round((1725.19 - 4300) / 4300 * 100, 1) == -59.9
    assert by["Delhi"]["big_gap"] is True
    assert by["Ludhiana"]["gap_pct"] == -11.1 and by["Ludhiana"]["big_gap"] is False
    assert by["Jaipur"]["gap_pct"] == 0.0
    assert [g["mandi"] for g in r["big_gap_mandis"]] == ["Delhi"]
    assert "gap_note" in r


def test_no_live_price_today_suggests_prediction(live):
    live(NONE)
    r = live_sell.tool_get_live_sell_options("Onion", "Amritsar", 10)
    assert r["live_available"] is False and r["best"] is None and r["options"] == []
    assert r["suggestion"] == "get_recommendations"
    assert r["prediction"]["sell_at"] == "Jaipur"
    assert "demo data" in r["prediction"]["label"]


def test_api_down(live):
    live(DOWN)
    r = live_sell.tool_get_live_sell_options("Onion")
    assert r["live_available"] is False and r["api_ok"] is False
    assert set(r["mandis_not_reached"]) == {"Amritsar", "Jalandhar", "Ludhiana", "Phagwara",
                                            "Delhi", "Chandigarh", "Jaipur"}


def test_api_raises(monkeypatch):
    def boom(crop, mandi=None):
        raise TimeoutError("down")
    monkeypatch.setattr(live_prices, "get_live_mandi_prices", boom)
    r = chat_engine.tool_get_live_sell_options("Onion")
    assert r["live_available"] is False
    reply = ask(QUERY, "en")["reply"]
    assert "No live price today" in reply
    assert "Jaipur" in reply  # predicted answer follows


def test_partial_outage_is_not_no_price(live):
    payload = dict(SOME, failed_states=["Punjab"],
                   prices=[p for p in SOME["prices"] if p["mandi"] != "Ludhiana"],
                   mandis_without_data=["Amritsar", "Jalandhar", "Ludhiana", "Phagwara", "Chandigarh"])
    live(payload)
    r = live_sell.tool_get_live_sell_options("Onion")
    # Chandigarh is queried in Punjab and Chandigarh, so a Punjab failure leaves it unknown too.
    assert set(r["mandis_not_reached"]) == {"Amritsar", "Jalandhar", "Ludhiana", "Phagwara", "Chandigarh"}
    assert r["mandis_without_data"] == []
    assert r["best"]["mandi"] == "Delhi"


def test_bad_input():
    assert "error" in live_sell.tool_get_live_sell_options("Rice")
    assert "error" in live_sell.tool_get_live_sell_options("Onion", "Delhi")  # not a Punjab origin mandi


def test_registered_for_llm():
    names = [t["function"]["name"] for t in chat_engine.TOOL_DEFS]
    assert "get_live_sell_options" in names
    assert chat_engine.TOOL_FN["get_live_sell_options"] is chat_engine.tool_get_live_sell_options
    assert "get_live_sell_options FIRST" in chat_engine.SYSTEM_PROMPT


# ── Offline chat + card ──────────────────────────────────────────────────────
@pytest.mark.parametrize("lang,based,place,gap", [
    ("en", "Based on today's real Agmarknet prices (27/11/2026)", "Sahnewal APMC (Ludhiana district)",
     "Model forecast vs today's real price"),
    ("hi", "आज के असली एगमार्कनेट भाव के आधार पर (27/11/2026)", "Sahnewal APMC (लुधियाना ज़िला)",
     "मॉडल का अनुमान बनाम आज का असली भाव"),
    ("pa", "ਅੱਜ ਦੇ ਅਸਲ ਐਗਮਾਰਕਨੈੱਟ ਭਾਅ ਦੇ ਆਧਾਰ 'ਤੇ (27/11/2026)", "Sahnewal APMC (ਲੁਧਿਆਣਾ ਜ਼ਿਲ੍ਹਾ)",
     "ਮਾਡਲ ਦਾ ਅੰਦਾਜ਼ਾ ਬਨਾਮ ਅੱਜ ਦਾ ਅਸਲ ਭਾਅ"),
])
def test_offline_reply_leads_with_live(live, lang, based, place, gap):
    live(SOME)
    out = ask(QUERY, lang)
    assert out["provider"] == "offline"
    assert out["tools_used"] == ["get_live_sell_options"]
    reply = out["reply"]
    lines = reply.splitlines()
    assert place in lines[0]                                 # answer first: the best place today
    assert "₹4,306.38" in lines[0] and "₹43,063.80" in lines[0]
    assert "27/11/2026" in lines[1]                          # today's real Agmarknet price and date
    assert gap in reply and "-59.9%" in reply                # the gap is never hidden
    assert len(lines) <= 4

    card = out["card"]
    assert card["type"] == "live_sell" and card["live"] is True
    assert card["live_date"] == TODAY
    assert card["best"]["label"] == place
    assert card["best"]["live_price_inr"] == "₹4,500"
    assert card["best"]["total_profit_inr"] == "₹43,063.80"
    assert len(card["no_price_today"]) == 4
    assert card["predicted"]["mandi"] == "Jaipur" and card["predicted"]["synthetic"] is True
    assert "-59.9%" in card["gap_note"]


def test_offline_no_live_falls_back_to_prediction_card(live):
    live(NONE)
    out = ask(QUERY, "hi")
    assert out["tools_used"] == ["get_live_sell_options", "get_recommendations"]
    assert "आज का लाइव भाव नहीं है" in out["reply"]
    assert "डेमो डेटा" in out["reply"]
    assert out["card"]["type"] == "recommendation"


def test_farmer_mode_uses_live(live):
    live(SOME)
    out = ask("x", "en", form={"crop": "Onion", "quantity_qtl": 5, "origin_mandi": "Ludhiana"})
    assert out["card"]["type"] == "live_sell"
    # From Ludhiana, Sahnewal is local (0 km): 4500 - 0 - 90 - 15 = 4395
    assert out["card"]["best"]["net_profit_per_qtl"] == 4395.0
    assert out["card"]["best"]["total_profit_inr"] == "₹21,975"


def test_llm_reply_gets_live_label_and_gap_note(live):
    """An LLM reply that skips the gap and adds the demo-data line is corrected from the tool JSON."""
    from lang_data import t
    live(SOME)
    res = live_sell.tool_get_live_sell_options("Onion", "Amritsar", 10)
    llm = "Best: Sahnewal APMC (Ludhiana district), you get ₹4,306.38/qtl.\n" + t("en", "synthetic")
    out = chat_engine._enforce_live_rules(llm, [{"tool": "get_live_sell_options", "args": {}, "result": res}], "en")
    lines = out.splitlines()
    assert lines[0] == f"Based on today's real Agmarknet prices ({TODAY}):"
    assert t("en", "synthetic") not in out
    assert "Delhi ₹1,725.19 vs ₹4,300 (-59.9%)" in out
    # A reply without live sell options is left alone.
    assert chat_engine._enforce_live_rules("hello", [], "en") == "hello"
