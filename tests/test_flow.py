"""
Phase 7: interactive conversation (DEMO_MODE / offline, fixture CSVs, no network).

  * slot-filling: missing quantity, missing crop, missing origin and all present, in en/hi/pa,
    with tap options; tapping (or typing) an answer continues the flow to a full answer + card
  * follow-up chips: 2-3 per answer, localized, and each chip parses to the intended intent
  * sell today vs wait section (numbers = profit_calculator / best_time_to_sell CSV, hidden when missing)
  * card fields used by the browser stepper / WhatsApp share, and the live prices strip
"""
import pytest

import chat_flow
import offline_bot
from conftest import ask

LANGS = ("en", "hi", "pa")

# (lang, earnings question with crop + origin but NO quantity, message with NO crop, message with everything)
# Only an intent that truly needs a detail asks for it: "how much will I earn" needs the quantity,
# "where to sell" does not (it answers per quintal).
MSGS = {
    "en": ("How much will I earn from onion from Amritsar?", "Where should I sell my crop?",
           "Where should I sell 10 quintal onion from Amritsar?"),
    "hi": ("अमृतसर से प्याज बेचकर कितनी कमाई होगी?", "मेरी फसल कहाँ बेचूँ?",
           "अमृतसर से 10 क्विंटल प्याज कहाँ बेचूँ?"),
    "pa": ("ਅੰਮ੍ਰਿਤਸਰ ਤੋਂ ਪਿਆਜ਼ ਵੇਚ ਕੇ ਕਿੰਨੀ ਕਮਾਈ ਹੋਵੇਗੀ?", "ਮੇਰੀ ਫ਼ਸਲ ਕਿੱਥੇ ਵੇਚਾਂ?",
           "ਅੰਮ੍ਰਿਤਸਰ ਤੋਂ 10 ਕੁਇੰਟਲ ਪਿਆਜ਼ ਕਿੱਥੇ ਵੇਚਾਂ?"),
}
SCRIPT = {"hi": ("ऀ", "ॿ"), "pa": ("਀", "੿")}


def _in_script(text, lang):
    if lang == "en":
        return True
    lo, hi = SCRIPT[lang]
    return any(lo <= ch <= hi for ch in text)


def _turn(history, msg, r):
    return history + [{"role": "user", "content": msg}, {"role": "assistant", "content": r["reply"]}]


@pytest.mark.parametrize("lang", LANGS)
def test_missing_quantity_asks_quantity_with_buttons(lang):
    msg = MSGS[lang][0]
    r = ask(msg, lang)
    assert r["provider"] == "flow" and r["card"] is None and r["tools_used"] == []
    assert _in_script(r["reply"], lang)
    opts = r["options"]
    assert opts["slot"] == "quantity"
    assert [i["key"] for i in opts["items"]] == [5, 10, 25, 50]
    assert opts["other"]["label"] and opts["other"]["placeholder"]
    assert r["pending"] == {"intent": "earnings", "sub": None, "text": msg, "crop": "Onion", "quantity_qtl": None,
                            "origin_mandi": "Amritsar", "target": None, "ask": "quantity"}

    # Tap "25 quintal" -> full answer with a card for 25 quintal
    tap = opts["items"][2]["label"]
    r2 = ask(tap, lang, _turn([], msg, r), pending=r["pending"])
    assert r2["provider"] == "offline" and r2["pending"] is None and r2["options"] is None
    card = r2["card"]
    assert card["crop"] == "Onion" and card["origin"] == "Amritsar" and card["quantity_qtl"] == 25
    assert card["best"]["total_profit"] == round(card["best"]["net_profit_per_qtl"] * 25, 2)


@pytest.mark.parametrize("lang", LANGS)
def test_typed_other_quantity_continues_flow(lang):
    msg = MSGS[lang][0]
    r = ask(msg, lang)
    r2 = ask("12", lang, _turn([], msg, r), pending=r["pending"])  # "✏️ Other" -> typed number
    assert r2["card"]["quantity_qtl"] == 12


@pytest.mark.parametrize("lang", LANGS)
def test_missing_crop_asks_crop_then_mandi(lang):
    msg = MSGS[lang][1]
    r = ask(msg, lang)
    assert r["provider"] == "flow" and r["options"]["slot"] == "crop"
    items = r["options"]["items"]
    assert [i["key"] for i in items] == ["Potato", "Onion", "Tomato", "Wheat"]
    assert [i["icon"] for i in items] == ["🥔", "🧅", "🍅", "🌾"]
    assert all(_in_script(i["label"], lang) for i in items)

    history = _turn([], msg, r)
    tap = items[3]["label"]                     # 🌾 wheat
    r = ask(tap, lang, history, pending=r["pending"])
    history = _turn(history, tap, r)
    # where to sell needs no quantity (per-quintal answer): the next and last question is the mandi
    assert r["options"]["slot"] == "origin" and r["pending"]["crop"] == "Wheat"
    assert [i["key"] for i in r["options"]["items"]] == ["Amritsar", "Jalandhar", "Ludhiana", "Phagwara"]

    tap = r["options"]["items"][2]["label"]     # 📍 Ludhiana
    r = ask(tap, lang, history, pending=r["pending"])
    assert r["provider"] == "offline" and r["pending"] is None
    card = r["card"]
    assert (card["crop"], card["origin"]) == ("Wheat", "Ludhiana")
    assert 2 <= len(r["followups"]) <= 3


@pytest.mark.parametrize("lang", LANGS)
def test_all_present_answers_directly(lang):
    r = ask(MSGS[lang][2], lang)
    assert r["provider"] == "offline"
    assert r["options"] is None and r["pending"] is None
    assert r["card"]["quantity_qtl"] == 10 and r["card"]["origin"] == "Amritsar"
    assert 2 <= len(r["followups"]) <= 3


def test_unclear_answer_asks_the_same_item_again():
    r = ask("How much will I earn from onion from Amritsar?")
    r2 = ask("not sure", "en", [], pending=r["pending"])
    assert r2["options"]["slot"] == "quantity"
    assert r2["reply"].startswith("Sorry")


def test_new_question_replaces_the_open_one():
    r = ask("How much will I earn from onion from Amritsar?")
    r2 = ask("How accurate is this?", "en", [], pending=r["pending"])
    # 2026-12-07: accuracy questions get the trust answer (model error in simple words, tests/test_units_share_help.py)
    assert r2["tools_used"] == ["get_data_info"] and r2["pending"] is None and "%" in r2["reply"]


def test_profit_question_keeps_prices_through_the_flow():
    msg = "I bought tomato at 1800. Profit if I sell in Delhi at 2200?"
    r = ask(msg)
    # Buy and sell prices given: a per-quintal answer needs no quantity, only the origin (distance).
    assert r["options"]["slot"] == "origin"
    h = _turn([], msg, r)
    r = ask("📍 Jalandhar", "en", h, pending=r["pending"])
    calc = next(t for t in r["tool_results"] if t["tool"] == "calculate_profit")
    assert calc["args"]["buy_price"] == 1800 and calc["args"]["sell_price"] == 2200
    assert calc["args"]["origin_mandi"] == "Jalandhar" and calc["args"]["sell_mandi"] == "Delhi"


def test_forged_pending_is_ignored():
    r = ask("Where should I sell?", "en", [], pending={"intent": "drop table", "crop": "Rice", "quantity_qtl": -5})
    assert r["options"]["slot"] == "crop"     # treated as a fresh message
    r = ask("hello", "en", [], pending={"intent": "drop table", "crop": "Rice", "quantity_qtl": -5})
    assert r["options"] is None and r["pending"] is None     # a greeting never gets the crop menu
    assert chat_flow.clean_pending({"intent": "where_to_sell", "crop": "Rice", "origin_mandi": "Mumbai",
                                    "quantity_qtl": 1e9})["crop"] is None


def test_llm_mode_also_asks_before_calling_a_provider(monkeypatch):
    monkeypatch.setenv("DEMO_MODE", "0")
    monkeypatch.setenv("SELL_ADVICE_LLM", "1")  # selling questions to the LLM (opt-in since 2026-12-03)
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    import llm_provider
    called = []
    monkeypatch.setattr(llm_provider, "chat_with_tools", lambda *a, **k: called.append(1))
    r = ask("Where should I sell onion?")
    assert r["provider"] == "flow" and not called


# ── Follow-up chips ──────────────────────────────────────────────────────────
@pytest.mark.parametrize("lang", LANGS)
def test_followups_after_where_to_sell_parse_to_their_intents(lang):
    r = ask(MSGS[lang][2], lang)
    chips = [c["text"] for c in r["followups"]]
    assert len(chips) == 3 and all(_in_script(c, lang) for c in chips)
    history = _turn([], MSGS[lang][2], r)
    import intent_router
    intents = [intent_router.understand(c, history, lang)["intent"] for c in chips]
    assert intents == ["sell_or_wait", "cost", "trend"]
    # each chip answers with the crop / origin / quantity from the conversation, no new questions
    for c in chips:
        r2 = ask(c, lang, history)
        assert r2["options"] is None and r2["reply"].strip()


@pytest.mark.parametrize("lang", LANGS)
def test_cost_chip_gives_itemised_costs(lang):
    first = MSGS[lang][2]
    r = ask(first, lang)
    cost_chip = r["followups"][1]["text"]
    r2 = ask(cost_chip, lang, _turn([], first, r))
    calc = next(t["result"] for t in r2["tool_results"] if t["tool"] == "calculate_profit")
    assert calc["sell_mandi"] == "Jaipur"     # best predicted mandi for onion from Amritsar in the fixtures
    from chat_scope import fmt_inr
    assert fmt_inr(calc["transport_cost"], 2) in r2["reply"]
    assert r2["followups"] and cost_chip not in [c["text"] for c in r2["followups"]]


@pytest.mark.parametrize("intent,keys", [
    ("best_time", ["fu_where", "fu_cost", "fu_accuracy"]),
    ("forecast", ["fu_today", "fu_where", "fu_when"]),
    ("live_price", ["fu_where", "fu_wait", "fu_accuracy"]),
    ("model_info", ["fu_where", "fu_today"]),
    (None, ["fu_where_crop", "fu_today_crop"]),
])
def test_followups_by_intent(intent, keys):
    from lang_data import TEMPLATES
    chips = chat_flow.followups(intent, "en")
    assert 2 <= len(chips) <= 3
    for chip, key in zip(chips, keys):
        prefix = TEMPLATES["en"][key].split("{")[0]
        assert chip["text"].startswith(prefix)


def test_unsupported_crop_reply_has_chips_for_supported_crops():
    r = ask("where to sell rice from Amritsar?")
    assert r["provider"] == "scope"
    assert [c["text"] for c in r["followups"]] == ["Where to sell Potato?", "Today's Onion price?"]


def test_farmer_form_gets_followups():
    r = ask("form", "hi", form={"crop": "Onion", "quantity_qtl": 20, "origin_mandi": "Amritsar"})
    assert len(r["followups"]) == 3


# ── Sell today vs wait ───────────────────────────────────────────────────────
def test_sell_timing_numbers_come_from_profit_calculator():
    import sell_timing
    from crop_costs import calculate_net_profit
    from profit_calculator import transit_days_for_distance
    res = sell_timing.tool_get_sell_timing("Onion", "Amritsar")
    rows = {r["key"]: r for r in res["rows"]}
    # fixture best day is 1 ("Sell now"): today's row is the pipeline's own result
    assert rows["today"]["source"] == "best_time_to_sell" and rows["today"]["is_best"]
    assert rows["today"]["net_profit_per_qtl"] == 1716.94
    # +3 days: 3-day forecast at each sell mandi, best_time_to_sell rule (transit + 2 extra days)
    expect = max(calculate_net_profit("Onion", "Amritsar", m, 1416.5, p, distance_km=d,
                                      days_held=transit_days_for_distance(d) + 2)["net_profit_per_qtl"]
                 for m, p, d in (("Jaipur", 3400.0, 648), ("Delhi", 1725.19, 436), ("Chandigarh", 1677.62, 229)))
    assert rows["d3"]["net_profit_per_qtl"] == expect
    assert "d7" not in rows  # the pipeline does not save a 7-day forecast; shown only when 7 is the best day


def test_card_has_timing_section_with_demo_label():
    r = ask("Where should I sell 10 quintal onion from Amritsar?")
    tm = r["card"]["timing"]
    assert tm["synthetic"] is True
    assert [row["days_ahead"] for row in tm["rows"]] == [0, 3]
    assert tm["rows"][0]["total_profit"] == round(tm["rows"][0]["net_profit_per_qtl"] * 10, 2)


def test_timing_section_hidden_without_best_time_csv(results_without):
    results_without("table_best_time_to_sell.csv")
    r = ask("Where should I sell 10 quintal onion from Amritsar?")
    assert r["card"] is not None and "timing" not in r["card"]


@pytest.mark.parametrize("lang,head", [("en", "Sell today or wait?"), ("hi", "आज बेचें या रुकें?"),
                                       ("pa", "ਅੱਜ ਵੇਚੀਏ ਜਾਂ ਰੁਕੀਏ?")])
def test_wait_chip_reply_shows_today_vs_wait(lang, head):
    first = MSGS[lang][2]
    r = ask(first, lang)
    r2 = ask(r["followups"][0]["text"], lang, _turn([], first, r))
    assert "get_sell_timing" in r2["tools_used"] and r2["options"] is None
    assert "₹1,716.94" in r2["reply"] and "₹1,700.42" in r2["reply"]   # today vs +3 days, from the tool
    assert r2["card"] and r2["card"].get("timing")


# ── Card fields for the stepper / share, and the live prices strip ──────────
def test_card_carries_per_quintal_values_and_share_fields():
    r = ask("Where should I sell 10 quintal onion from Amritsar?")
    card = r["card"]
    assert card["as_of"]
    assert card["summary_head"] in card["summary"]
    tpl = card["summary_total_tpl"]["profit"]
    assert "{q}" in tpl and "{amt}" in tpl
    for row in card["comparison"]:
        assert isinstance(row["net_profit_per_qtl"], float)


def test_live_strip_degrades_and_shows_real_prices(monkeypatch):
    import live_prices
    import live_strip
    live_strip._cache.update(at=0.0, data=None)
    s = live_strip.get_strip("hi")           # conftest stub: no live price anywhere
    assert s["any"] is False and len(s["items"]) == 4

    def some_live(crop, mandi=None):
        if crop != "Onion":
            raise TimeoutError("Agmarknet timed out")
        return {"available": True, "arrival_date": "27/11/2026", "prices": [
            {"mandi": "Ludhiana", "market": "Ludhiana", "modal_price_rs_qtl": 2450.0, "main_market": True,
             "arrival_date": "27/11/2026"}]}
    monkeypatch.setattr(live_prices, "get_live_mandi_prices", some_live)
    live_strip._cache.update(at=0.0, data=None)
    s = live_strip.get_strip("pa")
    onion = next(i for i in s["items"] if i["crop"] == "Onion")
    assert s["any"] is True and onion["price_inr"] == "₹2,450" and onion["mandi_label"] == "ਲੁਧਿਆਣਾ"
    assert onion["ask"] == "ਅੱਜ ਪਿਆਜ਼ ਦਾ ਭਾਅ?"
    assert not any(i["available"] for i in s["items"] if i["crop"] != "Onion")
    live_strip._cache.update(at=0.0, data=None)
