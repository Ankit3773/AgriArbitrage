"""
Regression tests for the chat audit (2026-11-30), offline, fixture CSVs, no network.

* Every trip loses money after costs -> the bot says "sell locally" (reply, card, best time,
  LLM path, live-sell prediction), never "best mandi: <loss-making mandi>".
* Follow-ups keep the quantity / crop / origin the farmer gave by tap or bare number.
* kg quantities, Hinglish "rukna", profit question with prices needs no quantity.
* Wheat with no origin in real-data mode, MAPE rounding, card when an LLM ran live sell only.
"""
import pytest

import llm_provider
import offline_bot
from chat_cards import build_card, local_sale
from conftest import ask
from test_real_data import real_results  # noqa: F401  (fixture)

# Fixture data: Onion from Jalandhar / Ludhiana and Tomato from Amritsar lose money at every mandi.
LOSS_MSGS = {
    "en": "Where should I sell 10 quintal onion from Ludhiana?",
    "hi": "लुधियाना से 10 क्विंटल प्याज कहाँ बेचूँ?",
    "pa": "ਲੁਧਿਆਣਾ ਤੋਂ 10 ਕੁਇੰਟਲ ਪਿਆਜ਼ ਕਿੱਥੇ ਵੇਚਾਂ?",
}
LOCAL_WORDS = {"en": "sell locally in Ludhiana", "hi": "लुधियाना में ही बेचें", "pa": "ਲੁਧਿਆਣਾ ਵਿੱਚ ਹੀ ਵੇਚੋ"}
BEST_MANDI = {"en": "Best mandi", "hi": "सबसे अच्छी मंडी", "pa": "ਸਭ ਤੋਂ ਵਧੀਆ ਮੰਡੀ"}


@pytest.mark.parametrize("lang", ["en", "hi", "pa"])
def test_all_loss_recommends_selling_locally(lang):
    r = ask(LOSS_MSGS[lang], lang)
    assert LOCAL_WORDS[lang] in r["reply"], r["reply"]
    assert BEST_MANDI[lang] not in r["reply"]       # no "Best mandi: Jaipur" with a loss
    assert "₹4,000" in r["reply"]                    # Ludhiana's price, from the tool result
    assert "₹40,000" in r["reply"]                   # 10 qtl x ₹4,000
    assert "₹835.50" in r["reply"]                   # Jaipur gives ₹835.50/qtl less
    assert "₹8,355" in r["reply"]                    # ...and ₹8,355 less for 10 qtl
    card = r["card"]
    assert card["sell_local"]["mandi"] == "Ludhiana"
    assert card["sell_local"]["price"] == 4000.0
    assert card["sell_local"]["total_profit"] == 40000.0
    assert card["summary_net_key"] == "sell_local"
    assert "Jaipur" not in card["summary"] or lang != "en"


def test_profitable_route_still_names_best_mandi():
    r = ask("Where should I sell 10 quintal onion from Amritsar?")
    assert "Best mandi: **Jaipur**" in r["reply"]
    assert "sell locally" not in r["reply"]
    assert "sell_local" not in r["card"]


def test_local_sale_helper():
    rec = {"origin_mandi": "Amritsar", "options": [
        {"sell_at": "Delhi", "buy_price_rs_qtl": 4030.0, "net_profit_per_qtl": -695.3},
        {"sell_at": "Jaipur", "buy_price_rs_qtl": 4030.0, "net_profit_per_qtl": -734.0}]}
    sl = local_sale(rec)
    assert sl["mandi"] == "Amritsar" and sl["price_rs_qtl"] == 4030.0
    assert sl["best_trip"]["sell_at"] == "Delhi"
    rec["options"][1]["net_profit_per_qtl"] = 5.0
    assert local_sale(rec) is None
    assert local_sale({"error": "x"}) is None


def test_single_losing_route_mentions_local_sale():
    r = ask("Is it profitable to sell 10 qtl onion in Delhi from Ludhiana?")
    assert "Selling locally in Ludhiana" in r["reply"]
    r = ask("Is it profitable to sell 10 qtl onion in Jaipur from Amritsar?")
    assert "Selling locally" not in r["reply"]


def test_best_time_all_loss_says_sell_locally():
    r = ask("When should I sell 10 quintal tomato from Ludhiana?")
    assert "selling locally in Ludhiana" in r["reply"]
    assert "← best" not in r["reply"]
    assert r["card"]["timing"]["all_loss"] is True


def test_live_sell_prediction_flags_local_sale():
    import live_sell
    res = live_sell.tool_get_live_sell_options("Onion", "Ludhiana", 10)
    assert res["prediction"]["sell_local"] is True
    res = live_sell.tool_get_live_sell_options("Onion", "Amritsar", 10)
    assert res["prediction"]["sell_local"] is False


@pytest.fixture
def gemini_names_loss_mandi(monkeypatch):
    """A fake Gemini that calls the tools and calls the loss-making mandi 'best' (the bug seen live)."""
    monkeypatch.setenv("DEMO_MODE", "0")
    monkeypatch.setenv("SELL_ADVICE_LLM", "1")  # selling questions to the LLM (opt-in since 2026-12-03)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setattr(llm_provider, "_sdk_available", lambda module: True)

    def gemini(messages, tools, lang, tool_fn):
        args = {"crop": "Onion", "origin_mandi": "Ludhiana", "quantity_qtl": 10}
        out = llm_provider.execute_tool("get_live_sell_options", args, tool_fn)
        return {"reply": "Prediction (model): Sell at Jaipur. Net profit: -₹835.50.",
                "tools_used": ["get_live_sell_options"],
                "tool_results": [{"tool": "get_live_sell_options", "args": args, "result": out}]}
    monkeypatch.setattr(llm_provider, "_ATTEMPTS", {"gemini": gemini})


def test_llm_loss_reply_is_replaced_by_sell_locally(gemini_names_loss_mandi):
    r = ask(LOSS_MSGS["en"])
    assert "sell locally in Ludhiana" in r["reply"]
    assert "Sell at Jaipur" not in r["reply"]
    assert r["card"]["sell_local"]["mandi"] == "Ludhiana"


def test_card_from_llm_live_sell_without_live_prices():
    args = {"crop": "Potato", "origin_mandi": "Jalandhar", "quantity_qtl": 20}
    res = {"crop": "Potato", "origin_mandi": "Jalandhar", "live_available": False, "options": []}
    card = build_card([{"tool": "get_live_sell_options", "args": args, "result": res}],
                      "Where to sell 20 quintal potato from Jalandhar?")
    assert card and card["origin"] == "Jalandhar" and card["crop"] == "Potato"
    assert card["quantity_qtl"] == 20


# ── Slots kept across turns ──────────────────────────────────────────────────
def _turn(history, msg, r):
    return history + [{"role": "user", "content": msg}, {"role": "assistant", "content": r["reply"]}]


def test_tapped_quantity_survives_follow_ups():
    h, pending = [], None
    for msg in ("Where should I sell onion?", "10", "Amritsar"):
        r = ask(msg, "en", h, pending=pending)
        pending = r["pending"]
        h = _turn(h, msg, r)
    assert r["tools_used"] and "10 quintal" in r["reply"]
    r = ask("And in Delhi?", "en", h)
    assert r["options"] is None, r["reply"]          # no second "How much onion?" question
    assert "10 quintal" in r["reply"]                # the tapped quantity is still used


def test_crop_survives_when_first_question_left_history():
    # Browser sends only the last 10 messages: the crop is only in the bot's replies now.
    h = [{"role": "assistant", "content": "**Best time to sell Onion from Amritsar**: Sell now."},
         {"role": "user", "content": "How accurate is this?"},
         {"role": "assistant", "content": "**Prediction model: Ridge**"}]
    p = offline_bot.parse("Today's price?", h)
    assert p["crop"] == "Onion"


def test_help_reply_is_not_used_as_context():
    h = [{"role": "user", "content": "hello"},
         {"role": "assistant", "content": offline_bot._help_reply("en")}]
    p = offline_bot.parse("Where to sell?", h)
    assert p["crop"] is None and p["quantity_qtl"] is None


@pytest.mark.parametrize("text,qty", [("500 kg pyaz", 5.0), ("250 kilo aloo", 2.5),
                                      ("300 किलो प्याज", 3.0), ("2 ton", 20.0), ("12 qtl", 12.0)])
def test_quantity_units(text, qty):
    assert offline_bot.parse_quantity(text) == qty


def test_hinglish_wait_is_best_time():
    assert offline_bot.detect_intent("Kya mujhe tamatar 3 din rukna chahiye?") == "best_time"
    # "truck" must not trigger the "ruk" keyword
    assert offline_bot.detect_intent("truck se onion kahan bechu") == "where_to_sell"


def test_profit_with_prices_does_not_ask_quantity():
    r = ask("I bought tomato at 1800. Profit if I sell in Delhi from Jalandhar at 2200?")
    assert r["options"] is None
    assert "calculate_profit" in r["tools_used"]


def test_model_mape_is_rounded():
    r = ask("How accurate is your model?")
    import re
    m = re.search(r"Average error: ([\d.]+)%", r["reply"])
    assert m is None or len(m.group(1).split(".")[-1]) <= 1


# ── Real data: wheat has no Punjab mandi ─────────────────────────────────────
def test_wheat_without_origin_asks_then_falls_back(real_results):  # noqa: F811
    # A bare crop is a price question: no quantity menu. Where-to-sell asks the mandi once (tap buttons),
    # then the fallback chain answers.
    r = ask("ਕਣਕ", "pa")
    assert r["provider"] != "flow" and r["options"] is None
    assert "MSP" in r["reply"]
    r = ask("ਕਣਕ ਕਿੱਥੇ ਵੇਚਾਂ?", "pa")
    assert r["provider"] == "flow" and r["pending"]["ask"] == "origin"
    r = ask("ਅੰਮ੍ਰਿਤਸਰ", "pa", pending=r["pending"])
    assert r["tools_used"] == ["get_nearby_options"]
    assert "ਅੰਮ੍ਰਿਤਸਰ" in r["reply"] and "ਦਿੱਲੀ" in r["reply"]


def test_wheat_today_price_is_not_blocked(real_results):  # noqa: F811
    r = ask("aaj gehu ka bhav")
    assert r["provider"] != "scope" and r["options"] is None
    assert "get_mandi_overview" in r["tools_used"]      # reported prices with their dates, plus MSP
    assert "MSP" in r["reply"]
