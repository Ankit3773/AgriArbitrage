"""
Offline (rule-based, DEMO_MODE=1) chat in English, Hindi and Punjabi:
detected crop / intent / mandi, and a recommendation card built from tool JSON.
"""
import pytest

import offline_bot
from conftest import ask

# (message, lang, crop, intent, origin mandi, sell mandi, quantity)
CASES = [
    # English (incl. typos)
    ("Where should I sell 10 quintal potato from Amritsar?", "en", "Potato", "where_to_sell", "Amritsar", None, 10),
    ("where to sell potatoe from amritsr", "en", "Potato", "where_to_sell", "Amritsar", None, None),
    ("best mandi for 5 qtl onion from Ludhiana", "en", "Onion", "where_to_sell", "Ludhiana", None, 5),
    ("onoin price in jaipr", "en", "Onion", "forecast", None, "Jaipur", None),
    ("profit on 20 quintal wheet from jalandar to dehli", "en", "Wheat", "profit", "Jalandhar", "Delhi", 20),
    # Hinglish (Latin script, picker on Hindi)
    ("amritsar se 10 quintal pyaz kahan bechu?", "hi", "Onion", "where_to_sell", "Amritsar", None, 10),
    ("tamatar kab bechu phagwara se", "hi", "Tomato", "best_time", "Phagwara", None, None),
    # Hindi (Devanagari)
    ("अमृतसर से 10 क्विंटल आलू कहाँ बेचूँ?", "hi", "Potato", "where_to_sell", "Amritsar", None, 10),
    ("लुधियाना से गेहूं दिल्ली में बेचूँ तो मुनाफ़ा कितना?", "hi", "Wheat", "profit", "Ludhiana", "Delhi", None),
    ("जयपुर में प्याज का भाव क्या रहेगा?", "hi", "Onion", "forecast", None, "Jaipur", None),
    # Punjabi (Gurmukhi) + Punjabi in Latin script
    ("ਅੰਮ੍ਰਿਤਸਰ ਤੋਂ 10 ਕੁਇੰਟਲ ਆਲੂ ਕਿੱਥੇ ਵੇਚਾਂ?", "pa", "Potato", "where_to_sell", "Amritsar", None, 10),
    ("ਲੁਧਿਆਣਾ ਤੋਂ 15 ਕੁਇੰਟਲ ਕਣਕ ਕਿੱਥੇ ਵੇਚਾਂ?", "pa", "Wheat", "where_to_sell", "Ludhiana", None, 15),
    ("ਜਲੰਧਰ ਤੋਂ ਪਿਆਜ਼ ਕਦੋਂ ਵੇਚਾਂ?", "pa", "Onion", "best_time", "Jalandhar", None, None),
    ("ਟਮਾਟਰ ਦਾ ਚੰਡੀਗੜ੍ਹ ਵਿੱਚ ਭਾਅ ਕੀ ਹੋਵੇਗਾ?", "pa", "Tomato", "forecast", None, "Chandigarh", None),
    ("kanak 8 quintal ambarsar ton kithe vechan", "pa", "Wheat", "where_to_sell", "Amritsar", None, 8),
]


@pytest.mark.parametrize("msg,lang,crop,intent,origin,sell,qty", CASES)
def test_parse_and_card(msg, lang, crop, intent, origin, sell, qty):
    p = offline_bot.parse(msg, [], lang)
    assert p["crop"] == crop
    assert p["intent"] == intent
    assert p["origin_mandi"] == origin
    assert p["sell_mandi"] == sell
    assert p["quantity_qtl"] == qty

    r = ask(msg, lang)
    if r["provider"] == "flow":
        # Slot-filling: the bot asks ONE missing item the question truly needs (tap options): here only
        # the farmer's mandi (where to sell / profit need no quantity) ...
        assert not origin and r["options"]["slot"] == "origin" and r["card"] is None
        # ... and the tapped answer(s) give the full answer with a card.
        history = [{"role": "user", "content": msg}, {"role": "assistant", "content": r["reply"]}]
        while r.get("pending"):
            tap = r["options"]["items"][1]["label"]
            r = ask(tap, lang, history, pending=r["pending"])
            history += [{"role": "user", "content": tap}, {"role": "assistant", "content": r["reply"]}]
        qty = qty or 10
        origin = origin or "Jalandhar"
    assert r["provider"] == "offline"
    assert r["lang"] == lang
    assert r["reply"].strip()
    card = r["card"]
    assert card is not None, "a recommendation/forecast question must return a card"
    assert card["crop"] == crop
    assert card["origin"] == (origin or "Amritsar")
    assert card["data_source"] == "synthetic"
    assert len(card["comparison"]) == 3
    if qty:
        assert card["quantity_qtl"] == qty
        assert "total_profit" in card["best"]


def test_languages_are_covered():
    langs = [c[1] for c in CASES]
    assert all(langs.count(l) >= 5 for l in ("en", "hi", "pa"))


def test_card_numbers_come_from_tool_json():
    r = ask("Where should I sell 10 quintal onion from Amritsar?")
    rec = next(t["result"] for t in r["tool_results"] if t["tool"] == "get_recommendations")
    best_opt = max(rec["options"], key=lambda o: o["net_profit_per_qtl"])
    best = r["card"]["best"]
    assert best["mandi"] == best_opt["sell_at"]
    assert best["net_profit_per_qtl"] == best_opt["net_profit_per_qtl"]
    assert best["forecast_price"] == best_opt["forecast_price_rs_qtl"]
    assert best["distance_km"] == best_opt["distance_km"]
    assert best["days_held"] == best_opt["days_held"]
    assert best["total_profit"] == round(best_opt["net_profit_per_qtl"] * 10, 2)
    # the same numbers appear in the reply text
    assert best["net_profit_per_qtl_inr"] in r["reply"]
    assert r["card"]["best_time"]["date"] == rec["best_time_to_sell"]["best_sell_date"]


def test_follow_up_uses_history():
    first = "amritsar se 10 quintal pyaz kahan bechu?"
    r1 = ask(first, "hi")
    history = [{"role": "user", "content": first}, {"role": "assistant", "content": r1["reply"]}]
    r2 = ask("aur Delhi mein?", "hi", history)
    p = offline_bot.parse("aur Delhi mein?", history, "hi")
    assert (p["crop"], p["origin_mandi"], p["quantity_qtl"], p["sell_mandi"]) == ("Onion", "Amritsar", 10, "Delhi")
    assert r2["card"]["focus"]["mandi"] == "Delhi"
    assert r2["card"]["focus"]["net_profit_per_qtl_inr"] in r2["reply"]
    assert "दिल्ली" in r2["reply"]


@pytest.mark.parametrize("lang,word", [("en", "Jaipur"), ("hi", "जयपुर"), ("pa", "ਜੈਪੁਰ")])
def test_farmer_mode_form(lang, word):
    r = ask("form", lang, form={"crop": "Onion", "quantity_qtl": 20, "origin_mandi": "Amritsar"})
    assert r["provider"] == "offline"
    card = r["card"]
    assert card["crop"] == "Onion" and card["quantity_qtl"] == 20 and card["origin"] == "Amritsar"
    assert card["best"]["label"] == word
    assert word in card["summary"]
    assert card["best"]["total_profit_inr"] in card["summary"]


def test_model_info_has_no_card():
    r = ask("How reliable are your predictions?")
    assert r["tools_used"] == ["get_data_info"] and "%" in r["reply"]   # trust answer (2026-12-07)
    assert r["card"] is None
