"""
Several crops in one message (multi_crop.py), season / best month and hold-until (seasonality.py), and a money
target (money_target.py), 2026-12-07. Offline: sell_advisor rows from SALE_ROWS, history from HISTORY below,
today pinned to 2026-12-02 by conftest.

Hand-worked numbers (cost model: fee 2 %, loading Rs 15, holding Wheat Rs 1.5/qtl/day, storage loss Wheat 0.02 %/day):
  Season fixture: month m averages 1,100 + 100 m (2024: 1,000 + 100 m, 2025: 1,200 + 100 m), so December is the
  dearest (Rs 2,300) and January the cheapest (Rs 1,200).
  Wheat held 2 Dec 2026 -> 15 Apr 2027 = 134 days at MSP 2,585: holding 201 + storage loss 69.28 = Rs 270.28;
  in hand 2,585 - 51.70 - 15 - 201 - 69.28 = Rs 2,248.02.
  Potato sold locally at Rs 1,000: 1,000 - 20 - 15 = Rs 965 in hand, so Rs 96,500 needs 100 quintal.
"""
from datetime import date

import pytest

import cost_model
import intent_router as ir
import money_target as mt
import multi_crop as mc
import price_trend
import seasonality as se
from conftest import SALE_ROWS, ask
from lang_data import t


def row(mandi, market, kind, price, km, days_old=0, source="live", date_="2026-12-02"):
    return {"mandi": mandi, "market": market, "kind": kind, "price": price, "date": date_, "source": source,
            "days_old": days_old, "km": km}


ROWS = {
    "Potato": [row("Amritsar", "Rayya APMC", "local", 1000, 0), row("Delhi", "Azadpur APMC", "nearby", 1400, 450)],
    "Onion": [row("Amritsar", "Rayya APMC", "local", 2000, 0), row("Jalandhar", "Jalandhar APMC", "nearby", 2300, 82)],
    "Tomato": [row("Amritsar", "Rayya APMC", "local", 655, 0), row("Delhi", "Azadpur APMC", "nearby", 1500, 450)],
    "Wheat": [row("Ludhiana", "Khanna APMC", "nearby", 2600, 141), row("Delhi", "Azadpur APMC", "nearby", 2700, 450)],
}


def _history():
    out = {}
    for crop in ("Onion", "Potato", "Tomato", "Wheat"):
        daily = {}
        for m in range(1, 13):
            for d in (1, 2, 3):
                daily[date(2024, m, d)] = 1000 + 100 * m
                daily[date(2025, m, d)] = 1200 + 100 * m
        out[(crop, "Amritsar")] = daily
    return out


@pytest.fixture(autouse=True)
def data(monkeypatch):
    for crop, rows in ROWS.items():
        SALE_ROWS[(crop, "Amritsar")] = rows
    monkeypatch.setattr(price_trend, "_real_history", _history)


# ── O. Several crops ─────────────────────────────────────────────────────────
@pytest.mark.parametrize("msg,expect", [
    ("mere paas aloo bhi hai pyaaz bhi, pehle kaunsa bechun", [("Potato", None), ("Onion", None)]),
    ("10 quintal aloo aur 5 quintal tamatar, dono kahan bechun", [("Potato", 10.0), ("Tomato", 5.0)]),
    ("aloo 20 quintal, pyaz 5 quintal", [("Potato", 20.0), ("Onion", 5.0)]),
    ("ਆਲੂ ਤੇ ਕਣਕ ਦੋਵੇਂ ਨੇ, ਕਿਹੜੀ ਪਹਿਲਾਂ ਵੇਚਾਂ", [("Potato", None), ("Wheat", None)]),
    ("दस क्विंटल प्याज और पांच क्विंटल टमाटर कहाँ बेचूं", [("Onion", 10.0), ("Tomato", 5.0)]),
])
def test_every_crop_with_its_quantity(msg, expect):
    assert mc.crop_quantities(msg) == expect
    f = ir.understand(msg, [], "en")
    assert f["intent"] == "multi_crop" and f["crop_qty"] == expect and f["ask"] is None


@pytest.mark.parametrize("crops,first,reason", [
    (["Potato", "Tomato"], "Tomato", "perishable"), (["Potato", "Onion"], "Onion", "perishable"),
    (["Potato", "Wheat"], "Potato", "perishable"),
])
def test_which_first_perishable(crops, first, reason):
    res = mc.tool_compare_crops([{"crop": c} for c in crops], "Amritsar")
    assert (res["first"], res["reason"]) == (first, reason)
    assert [x["crop"] for x in res["crops"]] == crops


def test_which_first_bigger_gain_when_equally_perishable(monkeypatch):
    monkeypatch.setattr(cost_model, "STORAGE_LOSS_PCT_PER_DAY", {"Potato": 0.1, "Onion": 0.1})
    res = mc.tool_compare_crops([{"crop": "Onion"}, {"crop": "Potato"}], "Amritsar")
    gains = {x["crop"]: x["gain_over_local_rs_qtl"] for x in res["crops"]}
    assert res["reason"] == "bigger_gain" and res["first"] == max(gains, key=gains.get)


@pytest.mark.parametrize("lang,msg,names", [
    ("en", "10 quintal aloo aur 5 quintal tamatar, dono kahan bechun", ["Potato", "Tomato", "10 quintal", "5 quintal"]),
    ("hi", "दस क्विंटल प्याज और पांच क्विंटल टमाटर कहाँ बेचूं", ["प्याज", "टमाटर", "10 क्विंटल", "5 क्विंटल"]),
    ("pa", "ਆਲੂ ਤੇ ਕਣਕ ਦੋਵੇਂ ਨੇ, ਕਿਹੜੀ ਪਹਿਲਾਂ ਵੇਚਾਂ", ["ਆਲੂ", "ਕਣਕ", "₹2,585"]),
])
def test_multi_crop_reply_never_drops_a_crop(lang, msg, names):
    r = ask(msg, lang)
    assert r["intent"] == "multi_crop" and r["provider"] == "offline"
    for n in names:
        assert n in r["reply"], n
    first_line = next(l for l in r["reply"].split("\n") if l.startswith("👉"))
    assert "compare_crops" in r["tools_used"] and first_line


# ── P. Season / best month ───────────────────────────────────────────────────
@pytest.mark.parametrize("msg,kind", [
    ("kis mahine pyaaz sabse mehenga hota hai", "best_month"), ("ਆਲੂ ਦਾ ਭਾਅ ਕਦੋਂ ਸਭ ਤੋਂ ਵੱਧ ਹੁੰਦਾ", "best_month"),
    ("which month is onion costliest", "best_month"), ("टमाटर किस महीने सबसे सस्ता होता है", "best_month"),
    ("December mein gehun bechun ya April tak rukun?", "hold"), ("ਹੁਣ ਵੇਚਾਂ ਜਾਂ ਅਪ੍ਰੈਲ ਤੱਕ ਰੁਕਾਂ?", "hold"),
    ("aloo kab bechun", None), ("tamatar abhi bechu ya ruku?", None), ("aloo ka rate kya hai", None),
])
def test_season_detection(msg, kind):
    assert se.asks_season(msg) == kind


def test_seasonality_by_month():
    res = se.tool_get_seasonality("Onion")
    assert res["mandi"] == "all"
    assert (res["highest"]["month"], res["highest"]["avg_rs_qtl"]) == (12, 2300)
    assert (res["lowest"]["month"], res["lowest"]["avg_rs_qtl"]) == (1, 1200)
    dec = next(x for x in res["months"] if x["month"] == 12)
    assert (dec["low_year_rs_qtl"], dec["high_year_rs_qtl"]) == (2200, 2400)


@pytest.mark.parametrize("lang,msg,words", [
    ("en", "kis mahine pyaaz sabse mehenga hota hai", ["December", "₹2,300", "January", "₹1,200", "2023–2026"]),
    ("pa", "ਆਲੂ ਦਾ ਭਾਅ ਕਦੋਂ ਸਭ ਤੋਂ ਵੱਧ ਹੁੰਦਾ", ["ਦਸੰਬਰ", "₹2,300", "ਜਨਵਰੀ", "₹1,200"]),
])
def test_best_month_reply_needs_no_mandi(lang, msg, words):
    r = ask(msg, lang)
    assert r["provider"] == "offline" and r["intent"] == "season"     # never asks for the mandi
    for w in words:
        assert w in r["reply"], w


def test_wheat_hold_till_april_uses_msp_and_storage():
    res = se.tool_hold_until("Wheat", 4, "Amritsar", 10)
    assert res["days"] == 134 and res["later_basis"] == "msp"
    assert res["holding_rs_qtl"] == 201.0 and res["storage_loss_rs_qtl"] == 69.28 and res["hold_cost_rs_qtl"] == 270.28
    assert res["later_net_rs_qtl"] == 2248.02
    assert res["now"]["mandi"] == "Delhi" and res["decision"] == "sell_now"


def test_wheat_december_or_april_reply():
    r = ask("December mein gehun bechun ya April tak rukun?")
    reply = r["reply"]
    assert r["intent"] == "season" and "Sell Wheat now" in reply
    for w in ("₹2,585", "April", "storage", "₹270.28", "₹2,248.02", "Uncertain"):
        assert w in reply, w


def test_hold_follow_up_in_punjabi_keeps_wheat():
    h = [{"role": "user", "content": "gehun 100 quintal amritsar"}, {"role": "assistant", "content": "..."}]
    r = ask("ਹੁਣ ਵੇਚਾਂ ਜਾਂ ਅਪ੍ਰੈਲ ਤੱਕ ਰੁਕਾਂ?", "pa", h)
    assert r["intent"] == "season" and "₹2,585" in r["reply"] and "ਅਪ੍ਰੈਲ" in r["reply"]


# ── N. Money target ──────────────────────────────────────────────────────────
@pytest.mark.parametrize("msg,amount", [
    ("mujhe 2 lakh chahiye, kitna aloo bechna padega", 200000), ("ਮੈਨੂੰ 50,000 ਚਾਹੀਦੇ, ਕਿੰਨਾ ਪਿਆਜ਼ ਵੇਚਾਂ", 50000),
    ("1 लाख के लिए कितना गेहूं बेचना होगा", 100000), ("ਡੇਢ ਲੱਖ ਚਾਹੀਦੇ", 150000), ("I need Rs 80000", 80000),
    ("vyapari 1800 de raha", None), ("10 quintal aloo kahan bechun", None), ("aloo 1500 ke liye?", None),
])
def test_money_target_parse(msg, amount):
    assert mt.parse_money_target(msg) == amount


def test_loan_is_still_out_of_scope():
    assert ir.understand("2 lakh ka loan chahiye", [], "en")["intent"] == "out_of_scope"


def test_quantity_for_amount_local_and_best():
    res = mt.tool_quantity_for_amount("Potato", 96500, "Amritsar")
    assert res["local"]["net_rs_qtl"] == 965.0 and res["local"]["quintals_needed"] == 100.0
    import math
    net = res["best"]["net_rs_qtl"]
    assert res["best"]["mandi"] == "Delhi" and net > 965
    assert res["quintals_needed"] == math.ceil(round(96500 / net * 10, 6)) / 10


@pytest.mark.parametrize("lang,msg,tap,amount", [
    ("en", "mujhe 2 lakh chahiye, kitna aloo bechna padega", "Amritsar", "₹2,00,000"),
    ("hi", "1 लाख के लिए कितना आलू बेचना होगा", "अमृतसर", "₹1,00,000"),
    ("pa", "ਮੈਨੂੰ 50,000 ਚਾਹੀਦੇ, ਕਿੰਨਾ ਆਲੂ ਵੇਚਾਂ", "ਅੰਮ੍ਰਿਤਸਰ", "₹50,000"),
])
def test_money_target_asks_mandi_then_gives_quintals(lang, msg, tap, amount):
    r1 = ask(msg, lang)
    assert r1["options"]["slot"] == "origin"
    label = next(it["label"] for it in r1["options"]["items"] if tap in it["label"])
    r2 = ask(label, lang, [{"role": "user", "content": msg}, {"role": "assistant", "content": r1["reply"]}],
             pending=r1["pending"])
    assert r2["intent"] == "money_target" and amount in r2["reply"]
    res = next(x["result"] for x in r2["tool_results"] if x["tool"] == "quantity_for_amount")
    assert f"{res['quintals_needed']:g}" in r2["reply"]


def test_money_target_without_crop_asks_crop_then_mandi():
    r1 = ask("mujhe 1 lakh chahiye")
    assert r1["options"]["slot"] == "crop"
    h = [{"role": "user", "content": "mujhe 1 lakh chahiye"}, {"role": "assistant", "content": r1["reply"]}]
    label = next(it["label"] for it in r1["options"]["items"] if "Potato" in it["label"])
    r2 = ask(label, "en", h, pending=r1["pending"])
    assert r2["options"]["slot"] == "origin"


def test_new_strings_in_every_language():
    from lang_data import LANGS
    for lg in LANGS:
        assert len(t(lg, "full_months").split(",")) == 12


def test_misspelt_mandi_is_not_a_second_crop():
    assert mc.crop_quantities("gehu bechna hai amratsar") == [("Wheat", None)]
    assert ir.understand("gehu bechna hai amratsar", [], "en")["intent"] == "where_to_sell"


def test_storage_cost_after_hold_answers_that_hold():
    h = [{"role": "user", "content": "gehun 100 quintal amritsar"}, {"role": "assistant", "content": "..."},
         {"role": "user", "content": "ਹੁਣ ਵੇਚਾਂ ਜਾਂ ਅਪ੍ਰੈਲ ਤੱਕ ਰੁਕਾਂ?"}, {"role": "assistant", "content": "..."}]
    r = ask("ਸਟੋਰੇਜ ਦਾ ਖਰਚਾ?", "pa", h)
    assert r["intent"] == "season" and r["reply"].startswith("134 ਦਿਨ") and "₹270.28" in r["reply"]
    assert ir.understand("storage ka kharcha kitna hai aloo ka", [], "en")["intent"] == "storage"
