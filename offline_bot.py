"""
offline_bot.py
==============
OFFLINE rule-based AgriBot: no LLM, no internet.

Detects crop, quantity (quintal), origin / sell mandi and intent
(where to sell, price forecast, profit, best time to sell, model accuracy)
from the farmer's message, calls the existing chat_engine.tool_* functions
directly and fills a simple English template. Every number in the reply comes
straight from a tool result (or simple arithmetic on it, e.g. total = per-qtl x qty).

Used by llm_provider.py as the last fallback, and always when DEMO_MODE=1.
"""

import re

from chat_scope import (
    DEFAULT_BUY_MANDI, SUPPORTED_BUY_MANDIS, SUPPORTED_SELL_MANDIS,
    find_crops, find_mandis, fmt_inr, get_data_source, normalize_text,
    scope_check, supported_list_text,
)

DISCLAIMER = "Note: This is a forecast estimate, not a guaranteed price."

# ── Intent keywords (English, Hinglish, Hindi, Punjabi) ──────────────────────
_INTENTS = [
    ("model_info", ["accurate", "accuracy", "reliable", "trust", "model", "rmse", "r2",
                    "how good", "sahi", "सटीक", "भरोसा", "ਸਹੀ", "ਭਰੋਸਾ"]),
    ("best_time",  ["when", "best time", "kab", "wait", "hold", "store", "कब", "रुक", "ਕਦੋਂ", "ਰੁਕ"]),
    ("profit",     ["profit", "munafa", "munafa", "fayda", "faida", "labh", "kamai", "earn",
                    "मुनाफा", "मुनाफ़ा", "फायदा", "फ़ायदा", "लाभ", "कमाई", "ਮੁਨਾਫ਼ਾ", "ਮੁਨਾਫਾ", "ਫ਼ਾਇਦਾ", "ਫਾਇਦਾ", "ਕਮਾਈ"]),
    ("forecast",   ["price", "rate", "bhav", "bhaav", "daam", "dam", "forecast", "predict",
                    "भाव", "दाम", "रेट", "कीमत", "ਭਾਅ", "ਰੇਟ", "ਕੀਮਤ"]),
    ("where_to_sell", ["where", "sell", "best mandi", "kahan", "kidhar", "bech", "vech",
                       "कहाँ", "कहां", "बेच", "ਕਿੱਥੇ", "ਵੇਚ"]),
]

# Live (today's real Agmarknet) price: a "today/live" word together with a price word,
# or an explicit "live price"/"mandi rate today" style phrase.
_TODAY_WORDS = ["today", "aaj", "aajka", "abhi", "current", "live", "latest",
                "आज", "अभी", "ਅੱਜ", "ਅਜ", "ਹੁਣ"]
_PRICE_WORDS = ["price", "rate", "bhav", "bhaav", "bhaw", "daam", "dam", "mandi rate",
                "भाव", "दाम", "रेट", "कीमत", "ਭਾਅ", "ਰੇਟ", "ਕੀਮਤ"]

_QTY_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(quintals?|qtls?|qtl|q|kwintal|quintal|क्विंटल|ਕੁਇੰਟਲ|tonnes?|tons?|टन|ਟਨ)(?![a-z])"
)
_NUM_RE = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)")


def _has(text: str, word: str) -> bool:
    if word.isascii():
        return re.search(r"(?<![a-z])" + re.escape(word), text) is not None
    return word in text


def _is_live_price(t: str) -> bool:
    return any(_has(t, w) for w in _TODAY_WORDS) and any(_has(t, w) for w in _PRICE_WORDS)


def detect_intent(text: str) -> str:
    t = normalize_text(text)
    for intent, words in _INTENTS:
        # "today's price" beats the generic price forecast; profit/timing/accuracy questions stay as they are.
        if intent == "forecast" and _is_live_price(t):
            return "live_price"
        if any(_has(t, w) for w in words):
            return intent
    return "where_to_sell"


def parse_quantity(text: str):
    """Quantity in quintals, or None. 1 tonne = 10 quintal."""
    t = normalize_text(text)
    m = _QTY_RE.search(t)
    if not m:
        return None
    qty = float(m.group(1))
    if m.group(2).startswith(("ton", "टन", "ਟਨ")):
        qty *= 10
    return qty


def parse_prices(text: str) -> list:
    """Numbers in the message that are not the quantity (e.g. buy/sell Rs/qtl)."""
    t = normalize_text(text)
    qty_span = None
    m = _QTY_RE.search(t)
    if m:
        qty_span = m.span(1)
    out = []
    for n in _NUM_RE.finditer(t):
        if qty_span and n.span(1) == qty_span:
            continue
        out.append(float(n.group(1)))
    return out


def parse(message: str, history: list | None = None) -> dict:
    """Extract crop, quantity, origin/sell mandi and intent from a message."""
    crops = find_crops(message)
    mandis = find_mandis(message)
    # Follow-ups like "and in Delhi?" reuse the crop from earlier user turns.
    if not crops and history:
        for h in reversed(history):
            if h.get("role") == "user":
                crops = find_crops(h.get("content", ""))
                if crops:
                    break
    origin = next((m for m in mandis if m in SUPPORTED_BUY_MANDIS), None)
    sell = next((m for m in mandis if m in SUPPORTED_SELL_MANDIS), None)
    return {
        "crop": crops[0] if crops else None,
        "quantity_qtl": parse_quantity(message),
        "origin_mandi": origin,
        "origin_assumed": origin is None,
        "sell_mandi": sell,
        "mandi": mandis[0] if mandis else None,
        "intent": detect_intent(message),
        "prices": parse_prices(message),
    }


# ── Formatting helpers ───────────────────────────────────────────────────────
def _days(n) -> str:
    return f"{n} day" if int(n) == 1 else f"{n} days"


def _money(v) -> str:
    v = float(v)
    return fmt_inr(v, 0 if v == int(v) else 2)


def _profit_word(v) -> str:
    return "net profit" if float(v) >= 0 else "net LOSS"


def _qty_txt(q) -> str:
    return f"{q:g} quintal"


def _footer(parts: list) -> str:
    if get_data_source() == "synthetic":
        parts.append("(These numbers come from synthetic demo data, not live mandi prices.)")
    parts.append(DISCLAIMER)
    return "\n".join(parts)


def _help_reply() -> str:
    return (
        "I can tell you where to sell, expected mandi prices, net profit and the best time to sell.\n"
        "Try: \"Where should I sell 10 quintal onion from Amritsar?\"\n"
        + supported_list_text("en")
    )


# ── Intent handlers ──────────────────────────────────────────────────────────
def _where_to_sell(p, tools, results):
    from chat_engine import tool_get_recommendations
    origin = p["origin_mandi"] or DEFAULT_BUY_MANDI
    res = tool_get_recommendations(p["crop"], origin)
    tools.append("get_recommendations")
    results.append({"tool": "get_recommendations",
                    "args": {"crop": p["crop"], "origin_mandi": origin}, "result": res})
    if "error" in res or not res.get("options"):
        return f"Sorry, I could not find selling options for {p['crop']} right now. Data is not available."

    opts = res["options"]
    best = opts[0]
    qty = p["quantity_qtl"]
    lines = []
    if p["origin_assumed"]:
        lines.append(f"(Assuming you are selling from {origin}.)")
    head = f"**{p['crop']} from {origin}**" + (f" ({_qty_txt(qty)})" if qty else "")
    lines.append(head)
    lines.append(
        f"Best mandi: **{best['sell_at']}**: expected price {_money(best['forecast_price_rs_qtl'])}/qtl "
        f"(buy price here {_money(best['buy_price_rs_qtl'])}/qtl), {best['distance_km']} km, "
        f"{_days(best['days_held'])}, {_profit_word(best['net_profit_per_qtl'])} "
        f"**{_money(abs(best['net_profit_per_qtl']))}/qtl**."
    )
    if qty:
        total = round(best["net_profit_per_qtl"] * qty, 2)
        lines.append(f"For {_qty_txt(qty)}: total {_profit_word(total)} about **{_money(abs(total))}**.")
    if best["net_profit_per_qtl"] < 0:
        lines.append("No mandi gives a profit after costs right now, so selling locally may be better.")
    if len(opts) > 1:
        lines.append("Other mandis:")
        for o in opts[1:]:
            lines.append(
                f"- {o['sell_at']}: {_money(o['forecast_price_rs_qtl'])}/qtl, {o['distance_km']} km, "
                f"{_days(o['days_held'])}, {_profit_word(o['net_profit_per_qtl'])} "
                f"{_money(abs(o['net_profit_per_qtl']))}/qtl"
            )
    bt = res.get("best_time_to_sell")
    if bt and bt.get("advice"):
        lines.append(f"Best time to sell: {bt['advice']}"
                     + (f" (around {bt['best_sell_date']} at {bt['best_sell_mandi']})" if bt.get("best_sell_date") else "")
                     + ".")
    return _footer(lines)


def _best_time(p, tools, results):
    from chat_engine import tool_get_recommendations
    origin = p["origin_mandi"] or DEFAULT_BUY_MANDI
    res = tool_get_recommendations(p["crop"], origin)
    tools.append("get_recommendations")
    results.append({"tool": "get_recommendations",
                    "args": {"crop": p["crop"], "origin_mandi": origin}, "result": res})
    bt = res.get("best_time_to_sell") if isinstance(res, dict) else None
    if not bt or not bt.get("advice"):
        # Timing table missing: fall back to the plain where-to-sell answer.
        tools.pop()
        results.pop()
        return _where_to_sell(p, tools, results)
    lines = []
    if p["origin_assumed"]:
        lines.append(f"(Assuming you are selling from {origin}.)")
    lines.append(f"**Best time to sell {p['crop']} from {origin}**: {bt['advice']}.")
    if bt.get("best_sell_date"):
        lines.append(f"Best date: {bt['best_sell_date']} at **{bt.get('best_sell_mandi', '')}**.")
    if bt.get("expected_profit") not in (None, ""):
        lines.append(f"Expected net profit: {_money(bt['expected_profit'])}/qtl.")
        if p["quantity_qtl"]:
            total = round(float(bt["expected_profit"]) * p["quantity_qtl"], 2)
            lines.append(f"For {_qty_txt(p['quantity_qtl'])}: about {_money(total)}.")
    return _footer(lines)


def _forecast(p, tools, results):
    if not p["sell_mandi"]:
        return _where_to_sell(p, tools, results)
    from chat_engine import tool_get_price_forecast
    res = tool_get_price_forecast(p["crop"], p["sell_mandi"])
    tools.append("get_price_forecast")
    results.append({"tool": "get_price_forecast",
                    "args": {"crop": p["crop"], "mandi": p["sell_mandi"]}, "result": res})
    if "error" in res:
        return f"Sorry, no price forecast is available for {p['crop']} in {p['sell_mandi']} right now."
    lines = [f"**{p['crop']} price in {p['sell_mandi']}**"]
    if "current_price_rs_qtl" in res:
        lines.append(f"Current price: {_money(res['current_price_rs_qtl'])}/qtl.")
    lines.append(f"Forecast price: **{_money(res['forecast_price_rs_qtl'])}/qtl** "
                 f"(about {_days(res.get('days_ahead', 3))} ahead).")
    if "buy_price_rs_qtl" in res:
        lines.append(f"Buy price in Punjab: {_money(res['buy_price_rs_qtl'])}/qtl.")
    return _footer(lines)


def _profit(p, tools, results):
    prices = p["prices"]
    if len(prices) < 2:
        # No buy/sell prices given: the recommendation table already has net profit.
        if p["sell_mandi"]:
            return _profit_for_mandi(p, tools, results)
        return _where_to_sell(p, tools, results)
    from chat_engine import tool_calculate_profit
    origin = p["origin_mandi"] or DEFAULT_BUY_MANDI
    sell_mandi = p["sell_mandi"] or "Delhi"
    args = {"crop": p["crop"], "buy_price": prices[0], "sell_price": prices[1],
            "origin_mandi": origin, "sell_mandi": sell_mandi}
    res = tool_calculate_profit(**args)
    tools.append("calculate_profit")
    results.append({"tool": "calculate_profit", "args": args, "result": res})
    if "error" in res:
        return "Sorry, I could not calculate the profit for that route. Please tell me the sell mandi."
    lines = []
    if p["origin_assumed"]:
        lines.append(f"(Assuming you are selling from {origin}.)")
    if not p["sell_mandi"]:
        lines.append(f"(Assuming you sell in {sell_mandi}.)")
    lines += [
        f"**{p['crop']}: buy {_money(res['buy_price'])}, sell {_money(res['sell_price'])} per qtl, "
        f"{origin} → {res['sell_mandi']}**",
        f"Price difference: {_money(res['revenue_per_qtl'])}",
        f"- Transport ({res['distance_km']:g} km): {_money(res['transport_cost'])}",
        f"- Mandi fee: {_money(res['mandi_fee'])}",
        f"- Loading/unloading: {_money(res['loading_unloading_cost'])}",
        f"- Shrinkage loss: {_money(res['shrinkage_loss'])}",
        f"- Holding ({_days(res['days_held'])}): {_money(res['holding_cost'])}",
        f"{_profit_word(res['net_profit_per_qtl']).capitalize()}: **{_money(abs(res['net_profit_per_qtl']))}/qtl**.",
    ]
    if p["quantity_qtl"]:
        total = round(res["net_profit_per_qtl"] * p["quantity_qtl"], 2)
        lines.append(f"For {_qty_txt(p['quantity_qtl'])}: total {_profit_word(total)} about **{_money(abs(total))}**.")
    return _footer(lines)


def _profit_for_mandi(p, tools, results):
    from chat_engine import tool_get_recommendations
    origin = p["origin_mandi"] or DEFAULT_BUY_MANDI
    res = tool_get_recommendations(p["crop"], origin)
    tools.append("get_recommendations")
    results.append({"tool": "get_recommendations",
                    "args": {"crop": p["crop"], "origin_mandi": origin}, "result": res})
    opt = next((o for o in res.get("options", []) if o["sell_at"] == p["sell_mandi"]), None)
    if not opt:
        return f"Sorry, I have no data for selling {p['crop']} from {origin} in {p['sell_mandi']}."
    lines = []
    if p["origin_assumed"]:
        lines.append(f"(Assuming you are selling from {origin}.)")
    lines.append(
        f"**{p['crop']}: {origin} → {opt['sell_at']}**: expected price {_money(opt['forecast_price_rs_qtl'])}/qtl, "
        f"{opt['distance_km']} km, {_days(opt['days_held'])}, {_profit_word(opt['net_profit_per_qtl'])} "
        f"**{_money(abs(opt['net_profit_per_qtl']))}/qtl**."
    )
    if p["quantity_qtl"]:
        total = round(opt["net_profit_per_qtl"] * p["quantity_qtl"], 2)
        lines.append(f"For {_qty_txt(p['quantity_qtl'])}: total {_profit_word(total)} about **{_money(abs(total))}**.")
    return _footer(lines)


def _model_info(p, tools, results):
    from chat_engine import tool_get_model_info
    res = tool_get_model_info()
    tools.append("get_model_info")
    results.append({"tool": "get_model_info", "args": {}, "result": res})
    if "error" in res:
        return "Sorry, model accuracy information is not available right now."
    lines = [
        f"**Prediction model: {res['best_model']}**",
        f"Typical error (RMSE): about ₹{res['rmse_rs_qtl']}/qtl.",
        f"R² score: {res['r2_score']} (closer to 1 is better).",
    ]
    if res.get("mape_pct") not in (None, "", "N/A"):
        lines.append(f"Average error: {res['mape_pct']}%.")
    if res.get("pick_accuracy_pct") not in (None, "", "N/A"):
        lines.append(f"It picked the best mandi {res['pick_accuracy_pct']}% of the time in backtests.")
    return _footer(lines)


def _live_price(p, tools, results):
    from chat_engine import tool_get_live_price
    mandi = p["mandi"]
    args = {"crop": p["crop"]} | ({"mandi": mandi} if mandi else {})
    res = tool_get_live_price(**args)
    tools.append("get_live_price")
    results.append({"tool": "get_live_price", "args": args, "result": res})
    if "error" in res:
        return f"Sorry, I could not look up today's price for {p['crop']} right now."

    live = res.get("live", {})
    where = f" in {mandi}" if mandi else ""
    lines = [f"**{p['crop']}{where}: today's price**"]
    if live.get("available"):
        lines.append(f"Today's real price (Agmarknet, {live['arrival_date']}):")
        rows = live["prices"]
        for r in rows[:8]:
            place = r["market"] if r["main_market"] else f"{r['market']}, {r['mandi']} district"
            if not mandi:
                place = f"{r['mandi']}: {place}"
            rng = ("" if r["min_price_rs_qtl"] == r["max_price_rs_qtl"] else
                   f" (range {_money(r['min_price_rs_qtl'])} to {_money(r['max_price_rs_qtl'])})")
            lines.append(f"- {place}: **{_money(r['modal_price_rs_qtl'])}/qtl**{rng}")
        if len(rows) > 8:
            lines.append(f"- ...and {len(rows) - 8} more markets.")
        if mandi and not any(r["main_market"] for r in rows):
            lines.append(f"({mandi} town market has no entry today; these are other markets in {mandi} district.)")
        if not mandi and live.get("mandis_without_data"):
            lines.append("No live price today: " + ", ".join(live["mandis_without_data"]) + ".")
    else:
        lines.append(f"Today's real price (Agmarknet): no live price for {p['crop']}{where or ' in our mandis'} today.")
        if live.get("api_ok") is False:
            lines.append("(The Agmarknet service could not be reached or is not configured.)")

    pred = res.get("predicted")
    if pred and pred.get("forecast_price_rs_qtl") is not None:
        lines.append(f"{pred['label']}: {_money(pred['forecast_price_rs_qtl'])}/qtl "
                     f"(about {_days(pred.get('days_ahead', 3))} ahead).")
        if pred.get("data_source") == "synthetic":
            lines.append("(The predicted price comes from synthetic demo data; only the Agmarknet line is real.)")
        lines.append(DISCLAIMER)
    elif not mandi:
        lines.append("Tell me a mandi (e.g. Ludhiana) to also see the model's predicted price.")
    return "\n".join(lines)


_HANDLERS = {
    "live_price": _live_price,
    "where_to_sell": _where_to_sell,
    "best_time": _best_time,
    "forecast": _forecast,
    "profit": _profit,
    "model_info": _model_info,
}


def answer(message: str, history: list | None = None, lang: str = "en") -> dict:
    """
    Answer a farmer's message without any LLM.

    Returns {"reply", "tools_used", "tool_results", "parsed"}.
    """
    tools, results = [], []
    scoped = scope_check(message, lang)
    if scoped:
        return {"reply": scoped, "tools_used": [], "tool_results": [], "parsed": {}}

    p = parse(message, history)
    if p["intent"] == "model_info":
        reply = _model_info(p, tools, results)
    elif not p["crop"]:
        reply = _help_reply()
    else:
        try:
            reply = _HANDLERS[p["intent"]](p, tools, results)
        except Exception as e:  # never let the offline bot crash the chat
            import logging
            logging.exception(f"offline_bot handler failed: {e}")
            reply = "Sorry, I could not read the price data right now. Please try again."
    return {"reply": reply, "tools_used": tools, "tool_results": results, "parsed": p}
