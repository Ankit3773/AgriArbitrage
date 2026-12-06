"""
Spoken numbers and man / bori sizes (U), truck sharing (Q), paperwork (S) and trust (V), 2026-12-07.
Offline: sell_advisor rows from SALE_ROWS, today pinned to 2026-12-02 by conftest.

Hand-worked freight (Rs 0.22 per quintal of vehicle space per km, Amritsar -> Delhi 450 km):
  12 + 13 qtl: alone each needs 2 mini trucks (20 qtl billed) = 20 x 0.22 x 450 = Rs 1,980;
  together 25 qtl = 1 tempo (25 billed) = Rs 2,475, split by quintals: Rs 1,188 and Rs 1,287,
  so the farmers save Rs 792 and Rs 693 (Rs 1,485 in all).
  10 + 10 qtl: 2 mini trucks either way, so the saving is Rs 0 (and the reply says why).
"""
import pytest

import help_desk
import intent_router as ir
import sell_advisor
import truck_share as ts
from conftest import SALE_ROWS, ask


def row(mandi, market, kind, price, km):
    return {"mandi": mandi, "market": market, "kind": kind, "price": price, "date": "2026-12-02", "source": "live",
            "days_old": 0, "km": km}


@pytest.fixture(autouse=True)
def rows():
    SALE_ROWS[("Potato", "Amritsar")] = [row("Amritsar", "Rayya APMC", "local", 1000, 0),
                                         row("Delhi", "Azadpur APMC", "nearby", 1400, 450)]
    SALE_ROWS[("Onion", "Amritsar")] = [row("Amritsar", "Rayya APMC", "local", 2000, 0),
                                        row("Jalandhar", "Jalandhar APMC", "nearby", 2300, 82)]


# ── U. Spoken numbers ────────────────────────────────────────────────────────
@pytest.mark.parametrize("text,qty", [
    ("dedh sau quintal aloo", 150.0), ("sava sau quintal gehun", 125.0), ("ਸਵਾ ਸੌ ਕੁਇੰਟਲ", 125.0),
    ("dhai sau quintal", 250.0), ("saadhe teen sau quintal", 350.0), ("paune do sau quintal", 175.0),
    ("डेढ़ सौ क्विंटल आलू", 150.0), ("सवा सौ क्विंटल गेहूं", 125.0), ("ਢਾਈ ਸੌ ਕੁਇੰਟਲ", 250.0),
    ("do sau quintal", 200.0), ("ढाई टन प्याज", 25.0), ("sava quintal", 1.25), ("dedh hazar kilo", 15.0),
    ("de do 5 quintal", 5.0), ("mere paas sau quintal hai", 100.0), ("saadhe sau quintal", 100.0),
])
def test_spoken_numbers(text, qty):
    assert ir.parse_quantity(text) == qty


@pytest.mark.parametrize("text,bare", [("ਸਵਾ ਸੌ", 125.0), ("dedh sau", 150.0), ("25", 25.0), ("das", 10.0)])
def test_spoken_bare_answer(text, bare):
    assert ir.bare_number(text) == bare


@pytest.mark.parametrize("text,count,unit,kg", [
    ("20 man aloo", 20, "man", None), ("100 bori pyaaz", 100, "bori", None), ("bees boriyan aloo", 20, "bori", None),
    ("ਪੰਜਾਹ ਬੋਰੀਆਂ ਆਲੂ", 50, "bori", None), ("10 मन गेहूं", 10, "man", None),
    ("100 bori pyaaz, 50 kilo wali", 100, "bori", 50), ("1 man = 40 kg, 20 man hai", 20, "man", 40),
])
def test_counted_units_are_never_quintals(text, count, unit, kg):
    assert ir.parse_count(text) == {"count": count, "unit": unit, "kg": kg}
    assert ir.parse_quantity(text) is None


@pytest.mark.parametrize("text", ["aloo kahan bechun", "mandi ka bhav", "20 quintal", "mandi 20 km"])
def test_no_counted_unit(text):
    assert ir.parse_count(text) is None


@pytest.mark.parametrize("lang,msg,unit_word,tap,mandi,conv", [
    ("en", "20 man aloo", "man", "40", "Amritsar", "20 man × 40 kg = 8 quintal"),
    ("hi", "100 बोरी आलू", "बोरी", "50", "अमृतसर", "100 बोरी × 50 किलो = 50 क्विंटल"),
    ("pa", "20 ਮਣ ਆਲੂ", "ਮਣ", "40", "ਅੰਮ੍ਰਿਤਸਰ", "20 ਮਣ × 40 ਕਿਲੋ = 8 ਕੁਇੰਟਲ"),
])
def test_unit_size_is_asked_before_any_price(lang, msg, unit_word, tap, mandi, conv):
    r1 = ask(msg, lang)
    assert r1["options"]["slot"] == "unit_size" and "₹" not in r1["reply"] and unit_word in r1["reply"]
    assert [it["key"] for it in r1["options"]["items"]] == [40, 50] and r1["options"]["other"]
    h = [{"role": "user", "content": msg}, {"role": "assistant", "content": r1["reply"]}]
    label = next(it["label"] for it in r1["options"]["items"] if tap in it["label"])
    r2 = ask(label, lang, h, pending=r1["pending"])
    assert r2["options"]["slot"] == "origin"
    h += [{"role": "user", "content": label}, {"role": "assistant", "content": r2["reply"]}]
    label = next(it["label"] for it in r2["options"]["items"] if mandi in it["label"])
    r3 = ask(label, lang, h, pending=r2["pending"])
    assert r3["reply"].startswith("⚖️ " + conv)
    q = float(conv.split("= ")[1].split()[0])
    sale = next(x for x in r3["tool_results"] if x["tool"] == "get_best_sale")
    assert sale["args"]["quantity_qtl"] == q


def test_typed_other_size():
    r1 = ask("100 bori pyaaz")
    h = [{"role": "user", "content": "100 bori pyaaz"}, {"role": "assistant", "content": r1["reply"]}]
    r2 = ask("45 kilo", "en", h, pending=r1["pending"])
    f = ir.understand("45 kilo", h, "en", r1["pending"])
    assert f["quantity_qtl"] == 45.0 and f["unit_kg"] == 45.0 and r2["options"]["slot"] == "origin"


def test_size_in_the_message_needs_no_question():
    f = ir.understand("100 bori pyaaz, 50 kilo wali", [], "en")
    assert f["quantity_qtl"] == 50.0 and f["ask"] == "origin"


# ── Q. Truck sharing ─────────────────────────────────────────────────────────
@pytest.mark.parametrize("msg,share", [
    ("padosi ke saath truck share karein to bhada kitna bachega", True), ("ਅਸੀਂ 3 ਕਿਸਾਨ ਮਿਲ ਕੇ 60 ਕੁਇੰਟਲ ਆਲੂ", True),
    ("हम दो किसान मिलकर गाड़ी ले जाएँ?", True), ("neighbour ke saath tempo le jaun?", True),
    ("aloo kahan bechun", False), ("truck kitne ka padega", False), ("ਮੇਰੇ ਨਾਲ ਪੰਜਾਬੀ ਵਿੱਚ ਗੱਲ ਕਰੋ", False),
])
def test_share_detection(msg, share):
    assert ts.asks_share(msg) is share


@pytest.mark.parametrize("msg,shares,split", [
    ("ਅਸੀਂ 3 ਕਿਸਾਨ ਮਿਲ ਕੇ 60 ਕੁਇੰਟਲ ਆਲੂ", [20.0, 20.0, 20.0], "equal"),
    ("mera 10 quintal aur padosi ka 15 quintal", [10.0, 15.0], "given"),
    ("milke 30 quintal le jayein", [15.0, 15.0], "two"),
    ("do kisan, dedh sau quintal", [75.0, 75.0], "equal"),
])
def test_parse_shares(msg, shares, split):
    sh = ts.parse_shares(msg)
    assert sh["shares"] == shares and sh["split"] == split


def test_share_saving_numbers():
    res = ts.tool_share_truck([12, 13], "Amritsar", to_mandi="Delhi")
    assert res["distance_km"] == 450 and res["shared_total_rs"] == 2475.0
    assert [f["alone_rs"] for f in res["farmers"]] == [1980.0, 1980.0]
    assert [f["shared_rs"] for f in res["farmers"]] == [1188.0, 1287.0]
    assert [f["saving_rs"] for f in res["farmers"]] == [792.0, 693.0] and res["saving_total_rs"] == 1485.0
    assert res["shared_plan"]["vehicles"] == [{"vehicle": "tempo", "capacity_qtl": 25, "count": 1}]


def test_share_reply_with_saving():
    r = ask("mera 12 quintal aur padosi ka 13 quintal, milke Delhi le jayein, amritsar se")
    assert r["intent"] == "truck_share" and r["provider"] == "offline"
    for w in ("₹2,475", "₹1,980", "₹1,188", "saves ₹792", "saves ₹693", "₹1,485", "tempo"):
        assert w in r["reply"], w


def test_share_conversation_asks_loads_then_mandi():
    r1 = ask("padosi ke saath truck share karein to bhada kitna bachega")
    assert r1["options"]["slot"] == "quantity" and r1["options"]["items"] == []
    h = [{"role": "user", "content": "padosi ke saath truck share karein to bhada kitna bachega"},
         {"role": "assistant", "content": r1["reply"]}]
    m2 = "pyaaz hai, mera 10 quintal aur padosi ka 10 quintal"
    r2 = ask(m2, "en", h, pending=r1["pending"])
    assert r2["options"]["slot"] == "origin"
    h += [{"role": "user", "content": m2}, {"role": "assistant", "content": r2["reply"]}]
    r3 = ask("Amritsar", "en", h, pending=r2["pending"])
    res = next(x["result"] for x in r3["tool_results"] if x["tool"] == "share_truck")
    assert res["destination"]["mandi"] == "Jalandhar" and res["saving_total_rs"] == 0
    assert "saves ₹0" in r3["reply"] and "No saving here" in r3["reply"]


def test_share_in_punjabi():
    h = [{"role": "user", "content": "ਅਸੀਂ 3 ਕਿਸਾਨ ਮਿਲ ਕੇ 60 ਕੁਇੰਟਲ ਆਲੂ ਲੈ ਜਾਈਏ ਤਾਂ?"}, {"role": "assistant", "content": "?"}]
    r = ask("📍 ਅੰਮ੍ਰਿਤਸਰ", "pa", h)
    assert r["intent"] == "truck_share"
    for w in ("60 ਕੁਇੰਟਲ", "3 ਕਿਸਾਨਾਂ", "ਟੈਂਪੂ", "₹"):
        assert w in r["reply"], w


# ── S. Paperwork ─────────────────────────────────────────────────────────────
@pytest.mark.parametrize("msg,sub", [
    ("paisa kab milega mandi mein bechne ke baad", "payment"), ("J-form kya hota hai", "jform"),
    ("ਆੜ੍ਹਤੀ ਨੇ ਪੈਸੇ ਨਹੀਂ ਦਿੱਤੇ", "dispute"), ("eNAM pe kaise bechun", "enam"), ("पैसा कब मिलेगा", "payment"),
    ("vyapari ne dhokha diya", "dispute"), ("mandi license kaise banta hai", "papers"),
    ("kitne paise milenge 10 quintal aloo", None), ("kab tak rukun to kitne paise milenge", None),
    ("aloo kahan bechun", None),
])
def test_paperwork_detection(msg, sub):
    assert help_desk.asks_paperwork(msg) == sub


@pytest.mark.parametrize("lang,msg,refer", [
    ("en", "paisa kab milega mandi mein bechne ke baad", "market committee"),
    ("en", "J-form kya hota hai", "Punjab Mandi Board"),
    ("pa", "ਆੜ੍ਹਤੀ ਨੇ ਪੈਸੇ ਨਹੀਂ ਦਿੱਤੇ", "ਮਾਰਕੀਟ ਕਮੇਟੀ"),
    ("en", "eNAM pe kaise bechun", "enam.gov.in"),
    ("hi", "पैसा कब मिलेगा", "पंजाब मंडी बोर्ड"),
])
def test_paperwork_reply_is_honest_with_referral(lang, msg, refer):
    r = ask(msg, lang)
    assert r["intent"] == "paperwork" and r["provider"] == "offline" and not r.get("options")
    assert refer in r["reply"] and "1800-180-1551" in r["reply"] and "₹" not in r["reply"]
    assert len(r["reply"].split("\n")) == 2
    assert r["followups"] and "Amritsar" in r["followups"][0]["text"] or "ਅੰਮ੍ਰਿਤਸਰ" in r["followups"][0]["text"] \
        or "अमृतसर" in r["followups"][0]["text"]


# ── V. Trust ─────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("msg,sub", [
    ("ye rate kahan se aaye", "source"), ("ये भाव कहाँ से आते हैं", "source"), ("Where do the prices come from?", "source"),
    ("tumhara andaza kitna sahi hota hai", "accuracy"), ("ਤੁਹਾਡੇ ਅੰਦਾਜ਼ੇ ਕਿੰਨੇ ਸਹੀ ਹਨ?", "accuracy"),
    ("agle mahine ka rate kya hoga", "horizon"), ("ਅਗਲੇ ਮਹੀਨੇ ਆਲੂ ਦਾ ਭਾਅ ਕੀ ਹੋਵੇਗਾ", "horizon"),
    ("ਕੀ ਇਹ ਭਾਅ ਪੱਕਾ ਹੈ?", "certain"), ("ye rate pakka hai?", "certain"),
    ("aloo kahan bechun", None), ("agle mahine bechun ya abhi", None), ("vyapari pe bharosa karun?", None),
    ("aloo ka rate kya hai", None),
])
def test_trust_detection(msg, sub):
    assert help_desk.asks_trust(msg) == sub


@pytest.fixture
def errors(monkeypatch):
    table = {1: 10.6, 3: 13.63, 7: 16.53}
    monkeypatch.setattr(sell_advisor, "model_error",
                        lambda h=3: {"mape_pct": table[h], "model": "Ridge (tuned)", "horizon_days": h, "source": "t"})


def test_source_reply_names_agmarknet_and_dates(monkeypatch):
    import price_trend
    from datetime import date
    monkeypatch.setattr(price_trend, "_real_history",
                        lambda: {("Potato", "Amritsar"): {date(2023, 1, 1): 900, date(2026, 11, 28): 700}})
    r = ask("ye rate kahan se aaye")
    assert r["intent"] == "trust" and not r.get("options")
    for w in ("Agmarknet", "data.gov.in", "1 Jan 2023", "28 Nov 2026"):
        assert w in r["reply"], w


def test_accuracy_reply_in_simple_words(errors):
    r = ask("tumhara andaza kitna sahi hota hai")
    for w in ("11%", "14%", "17%", "₹864", "₹1,136"):
        assert w in r["reply"], w
    assert "100%" not in r["reply"]


def test_accuracy_without_horizon_table_uses_overall_error():
    r = ask("tumhara andaza kitna sahi hota hai")
    assert "3%" in r["reply"] and "demo" in r["reply"]     # fixture results: Ridge MAPE 3.4 %, synthetic data


def test_next_month_is_beyond_the_forecast(errors):
    r = ask("agle mahine ka rate kya hoga")
    assert "7 days" in r["reply"] and "₹" not in r["reply"] and not r.get("options")


@pytest.mark.parametrize("lang,word", [("pa", "ਐਗਮਾਰਕਨੈੱਟ"), ("en", "Agmarknet"), ("hi", "एगमार्कनेट")])
def test_certain_reply_live_vs_estimate(errors, lang, word):
    msg = {"pa": "ਕੀ ਇਹ ਭਾਅ ਪੱਕਾ ਹੈ?", "en": "ye rate pakka hai?", "hi": "क्या ये भाव पक्का है?"}[lang]
    r = ask(msg, lang)
    assert r["intent"] == "trust" and word in r["reply"] and "14%" in r["reply"] and "100%" not in r["reply"]
