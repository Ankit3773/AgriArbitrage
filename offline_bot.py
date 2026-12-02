"""
offline_bot.py
==============
OFFLINE rule-based AgriBot: no LLM, no internet.

Detects crop, quantity (quintal), origin / sell mandi and intent
(where to sell, price forecast, profit, best time to sell, model accuracy)
from the farmer's message, calls the existing chat_engine.tool_* functions
directly and fills a reply template in the farmer's language (lang_data.py:
English, Hindi, Punjabi). Every number in the reply comes
straight from a tool result (or simple arithmetic on it, e.g. total = per-qtl x qty).

Used by llm_provider.py as the last fallback, and always when DEMO_MODE=1.
"""

import re

from chat_scope import (
    DEFAULT_BUY_MANDI, SUPPORTED_BUY_MANDIS, SUPPORTED_SELL_MANDIS,
    find_crops, find_mandis, fmt_inr, get_data_source, local_name, normalize_text,
    scope_check, supported_list_text,
)
from lang_data import norm_lang, t, translate_advice

DISCLAIMER = t("en", "disclaimer")

# ── Intent keywords (English, Hinglish, Hindi, Punjabi) ──────────────────────
_INTENTS = [
    ("model_info", ["accurate", "accuracy", "reliable", "trust", "model", "rmse", "r2",
                    "how good", "sahi", "सटीक", "भरोसा", "ਸਹੀ", "ਭਰੋਸਾ"]),
    ("best_time",  ["when", "best time", "kab", "wait", "hold", "store", "ruk", "intezar", "intzar",
                    "कब", "रुक", "इंतज़ार", "इंतजार", "ਕਦੋਂ", "ਰੁਕ", "ਉਡੀਕ"]),
    ("cost",       ["cost", "kharcha", "kharch", "expense", "खर्च", "ਖਰਚ", "ਖ਼ਰਚ"]),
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
    r"(\d+(?:\.\d+)?)\s*(quintals?|qtls?|qtl|q|kwintal|quintal|क्विंटल|ਕੁਇੰਟਲ|tonnes?|tons?|टन|ਟਨ"
    r"|kgs?|kilos?|kilograms?|किलोग्राम|ਕਿਲੋਗ੍ਰਾਮ|किलो|ਕਿਲੋ)(?![a-z]|मी|ਮੀ)"  # not "किलोमीटर"/"ਕਿਲੋਮੀਟਰ" (km)
)
_NUM_RE = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)")


def _has(text: str, word: str) -> bool:
    if word.isascii():
        return re.search(r"(?<![a-z])" + re.escape(word), text) is not None
    return word in text


def _is_live_price(t: str) -> bool:
    return any(_has(t, w) for w in _TODAY_WORDS) and any(_has(t, w) for w in _PRICE_WORDS)


def detect_intent(text: str, explicit: bool = False):
    """
    Intent of a message. With explicit=True returns (intent, matched): matched is False
    when no keyword was found and "where_to_sell" is only the default (e.g. "aur Delhi mein?").
    """
    t = normalize_text(text)

    def found(intent):
        return (intent, True) if explicit else intent

    try:  # "nearest / nearby / aas paas / najdeek / ਨੇੜੇ mandi" beats every other keyword
        from nearest_mandi import asks_nearby
        if asks_nearby(text):
            return found("nearby")
    except ImportError:  # pragma: no cover
        pass
    try:  # questions that need no crop: never answered with the crop menu (general_chat.py, mandi_overview.py)
        import general_chat
        import mandi_overview
        named_crop = bool(find_crops(text))
        if general_chat.asks_msp(text):
            return found("msp")
        if not named_crop and mandi_overview.asks_overview(text):
            return found("mandi_overview")
        if named_crop and mandi_overview.asks_costly(text):
            return found("live_price")  # "is onion costly today?" ("costly" is not "cost")
    except ImportError:  # pragma: no cover
        named_crop = True
    for intent, words in _INTENTS:
        # "today's price" beats the generic price forecast; profit/timing/accuracy questions stay as they are.
        if intent == "forecast" and _is_live_price(t):
            return found("live_price")
        if any(_has(t, w) for w in words):
            return found(intent)
    if not named_crop and not find_mandis(text):
        kind = general_chat.kind_of(text)
        if kind:
            return found(kind)
    return ("where_to_sell", False) if explicit else "where_to_sell"


def parse_quantity(text: str):
    """Quantity in quintals, or None. 1 tonne = 10 quintal."""
    t = normalize_text(text)
    m = _QTY_RE.search(t)
    if not m:
        return None
    qty = float(m.group(1))
    if m.group(2).startswith(("ton", "टन", "ਟਨ")):
        qty *= 10
    elif m.group(2).startswith(("kg", "kilo", "किलो", "ਕਿਲੋ")):
        qty = round(qty / 100, 2)  # 1 quintal = 100 kg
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


_HELP_SAMPLES = None


def _is_help_text(text: str) -> bool:
    """True for the bot's help / scope / capability replies, which name sample crops, mandis and quantities."""
    global _HELP_SAMPLES
    if _HELP_SAMPLES is None:
        from lang_data import LANGS
        _HELP_SAMPLES = [t(lg, "help").split("\n")[-1] for lg in LANGS]
    if any(s in text for s in _HELP_SAMPLES):
        return True
    try:
        from general_chat import is_capability_text
        return is_capability_text(text)
    except ImportError:  # pragma: no cover
        return False


def _from_history(history, fn, assistant_fn=None):
    """
    Latest non-empty value from earlier turns, or None: fn(user text), or, when given,
    assistant_fn(bot reply). Bot replies repeat the slots the farmer answered with a bare tap or
    number ("10", "📍 Amritsar"), and the browser only sends the last 10 messages, so the farmer's
    first question may already be gone.
    """
    for h in reversed(history or []):
        text = h.get("content", "") or ""
        if h.get("role") == "user":
            v = fn(text)
        elif assistant_fn is not None and h.get("role") == "assistant" and not _is_help_text(text):
            v = assistant_fn(text)
        else:
            continue
        if v:
            return v
    return None


def _one(found: list):
    """The single item of a list, else None (a reply listing several crops/mandis says nothing about this one)."""
    return found if len(found) == 1 else None


def parse(message: str, history: list | None = None, lang: str = "en", override: dict | None = None) -> dict:
    """
    Extract crop, quantity, origin/sell mandi and intent from a message.

    Follow-ups ("aur Delhi mein?", "and from Ludhiana?") reuse the crop, origin mandi and
    quantity of earlier user turns. `override` (farmer-mode form) wins over parsing.
    """
    crops = find_crops(message)
    mandis = find_mandis(message)
    if not crops and history:
        crops = _from_history(history, find_crops, lambda txt: _one(find_crops(txt))) or []

    def _origin(txt):
        return next((m for m in find_mandis(txt) if m in SUPPORTED_BUY_MANDIS), None)

    origin = next((m for m in mandis if m in SUPPORTED_BUY_MANDIS), None)
    if origin is None and history:
        origin = _from_history(
            history, _origin,
            lambda txt: (_one([m for m in find_mandis(txt) if m in SUPPORTED_BUY_MANDIS]) or [None])[0])
    sell = next((m for m in mandis if m in SUPPORTED_SELL_MANDIS), None)
    qty = parse_quantity(message)
    if qty is None and history:
        qty = _from_history(history, parse_quantity, parse_quantity)
    intent, matched = detect_intent(message, explicit=True)
    if not matched and sell:
        intent = "mandi_profit"  # "aur Delhi mein?": numbers for that one mandi
    if not crops and (intent in ("forecast", "live_price") or (not matched and mandis)):
        intent = "mandi_overview"  # "price in Amritsar?" / "Amritsar?" with no crop anywhere: all crops there
    elif (not matched and not mandis and parse_quantity(message) is None and not find_crops(message)
          and not override):
        # No keyword and no crop / mandi / quantity of its own ("tell me a joke", "ok", "hmm"): a general
        # message, not a repeat of the last where-to-sell question with the crop from history.
        intent = "general"
    p = {
        "crop": crops[0] if crops else None,
        "quantity_qtl": qty,
        "origin_mandi": origin,
        "origin_assumed": origin is None,
        "sell_mandi": sell,
        "mandi": mandis[0] if mandis else None,
        "intent": intent,
        "prices": parse_prices(message),
        "lang": norm_lang(lang),
    }
    if override:
        p.update({k: v for k, v in override.items() if k in ("crop", "origin_mandi", "quantity_qtl") and v})
        p["origin_assumed"] = not p["origin_mandi"]
        p["sell_mandi"] = None
        p["intent"] = "where_to_sell"
    return p


# ── Formatting helpers ───────────────────────────────────────────────────────
def _days(n, lang="en") -> str:
    return t(lang, "day" if int(n) == 1 else "days", n=n)


def _money(v) -> str:
    v = float(v)
    return fmt_inr(v, 0 if v == int(v) else 2)


def _profit_word(v, lang="en") -> str:
    return t(lang, "profit" if float(v) >= 0 else "loss")


def _qty_txt(q, lang="en") -> str:
    return t(lang, "qty", q=f"{q:g}")


def _n(name, lang) -> str:
    """Crop / mandi display name in the reply language."""
    return local_name(name, lang) if name else name


def _footer(parts: list, lang="en") -> str:
    if get_data_source() == "synthetic":
        parts.append(t(lang, "synthetic"))
    parts.append(t(lang, "disclaimer"))
    return "\n".join(parts)


def _help_reply(lang="en") -> str:
    return t(lang, "help") + "\n" + supported_list_text(lang)


def _total_line(per_qtl, qty, lang) -> str:
    total = round(float(per_qtl) * qty, 2)
    return t(lang, "total_line", qty=_qty_txt(qty, lang), pword=_profit_word(total, lang),
             amt=_money(abs(total)))


def _recommendations(p, tools, results):
    from chat_engine import tool_get_recommendations
    origin = p["origin_mandi"] or DEFAULT_BUY_MANDI
    res = tool_get_recommendations(p["crop"], origin)
    tools.append("get_recommendations")
    results.append({"tool": "get_recommendations",
                    "args": {"crop": p["crop"], "origin_mandi": origin}, "result": res})
    return origin, res


# ── Intent handlers ──────────────────────────────────────────────────────────
def _where_to_sell(p, tools, results):
    L = p["lang"]
    origin, res = _recommendations(p, tools, results)
    if "error" in res or not res.get("options"):
        return t(L, "no_options", crop=_n(p["crop"], L))

    opts = res["options"]
    best = opts[0]
    qty = p["quantity_qtl"]
    lines = []
    if p["origin_assumed"]:
        lines.append(t(L, "assume_origin", origin=_n(origin, L)))
    lines.append(t(L, "head_from", crop=_n(p["crop"], L), origin=_n(origin, L),
                   qty=f" ({_qty_txt(qty, L)})" if qty else ""))
    from chat_cards import local_sale
    local = local_sale(res)
    if local:
        return _footer(lines + _local_lines(local, opts, qty, L), L)
    lines.append(t(L, "best_line", mandi=_n(best["sell_at"], L),
                   price=_money(best["forecast_price_rs_qtl"]), buy=_money(best["buy_price_rs_qtl"]),
                   km=best["distance_km"], days=_days(best["days_held"], L),
                   pword=_profit_word(best["net_profit_per_qtl"], L),
                   profit=_money(abs(best["net_profit_per_qtl"]))))
    if qty:
        lines.append(_total_line(best["net_profit_per_qtl"], qty, L))
    if len(opts) > 1:
        lines.append(t(L, "other_mandis"))
        for o in opts[1:]:
            lines.append("- " + t(L, "other_line", mandi=_n(o["sell_at"], L),
                                  price=_money(o["forecast_price_rs_qtl"]), km=o["distance_km"],
                                  days=_days(o["days_held"], L),
                                  pword=_profit_word(o["net_profit_per_qtl"], L),
                                  profit=_money(abs(o["net_profit_per_qtl"]))))
    bt = res.get("best_time_to_sell")
    if bt and bt.get("advice"):
        when = (t(L, "when", date=bt["best_sell_date"], mandi=_n(bt.get("best_sell_mandi", ""), L))
                if bt.get("best_sell_date") else "")
        lines.append(t(L, "best_time_short", advice=translate_advice(bt["advice"], L), when=when))
    return _footer(lines, L)


def _local_lines(local, opts, qty, L) -> list:
    """
    Every trip loses money after costs: lead with "sell locally" at the origin's latest price,
    then show how much less each mandi would give (all numbers from the recommendation result).
    """
    origin = _n(local["mandi"], L)
    lines = [t(L, "local_best", origin=origin, price=_money(local["price_rs_qtl"]))]
    if qty:
        lines.append(t(L, "local_total", qty=_qty_txt(qty, L), amt=_money(round(local["price_rs_qtl"] * qty, 2))))
    lines.append(t(L, "local_vs_head", origin=origin))
    for o in opts:
        lines.append("- " + t(L, "local_vs_line", mandi=_n(o["sell_at"], L), price=_money(o["forecast_price_rs_qtl"]),
                              km=o["distance_km"], days=_days(o["days_held"], L),
                              amt=_money(abs(o["net_profit_per_qtl"]))))
    if qty:
        trip = local["best_trip"]
        lines.append(t(L, "local_vs_total", mandi=_n(trip["sell_at"], L), qty=_qty_txt(qty, L),
                       amt=_money(abs(round(float(trip["net_profit_per_qtl"]) * qty, 2)))))
    return lines


def _local_note(origin, buy_price, net, L) -> list:
    """One line for a single route that loses money: selling at the origin gives more."""
    try:
        if float(net) < 0 and float(buy_price) > 0:
            return [t(L, "local_note", origin=_n(origin, L), price=_money(buy_price))]
    except (TypeError, ValueError):
        pass
    return []


def _sell_today(p, tools, results):
    """
    Where to sell: TODAY's real Agmarknet prices first (live_sell.py). If no mandi has a
    live price today, say so honestly and give the model's predicted answer (demo data).
    """
    L = p["lang"]
    from chat_engine import tool_get_live_sell_options
    origin = p["origin_mandi"] or DEFAULT_BUY_MANDI
    qty = p["quantity_qtl"]
    args = {"crop": p["crop"], "origin_mandi": origin, "quantity_qtl": qty or 10}
    res = tool_get_live_sell_options(**args)
    tools.append("get_live_sell_options")
    results.append({"tool": "get_live_sell_options", "args": args, "result": res})
    synthetic = get_data_source() == "synthetic"

    if "error" in res or not res.get("live_available"):
        lines = [t(L, "ls_none", crop=_n(p["crop"], L), label=t(L, "pred_label_demo" if synthetic else "pred_label"))]
        if res.get("api_ok") is False:
            lines.append(t(L, "live_api_down"))
        elif res.get("mandis_not_reached"):
            lines.append(t(L, "ls_unreached", names=", ".join(_n(m, L) for m in res["mandis_not_reached"])))
        return "\n".join(lines) + "\n" + _where_to_sell(p, tools, results)

    def place(o):
        return t(L, "ls_place", market=o["market"], district=_n(o["district"], L))

    best = res["best"]
    lines = []
    if p["origin_assumed"]:
        lines.append(t(L, "assume_origin", origin=_n(origin, L)))
    lines.append(t(L, "ls_head", crop=_n(p["crop"], L), origin=_n(origin, L),
                   qty=f" ({_qty_txt(qty, L)})" if qty else ""))
    lines.append(t(L, "ls_based", date=res["arrival_date"]))
    lines.append(t(L, "ls_best", place=place(best), price=_money(best["live_price_rs_qtl"]),
                   lo=_money(best["range_min_rs_qtl"]), hi=_money(best["range_max_rs_qtl"]),
                   km=best["distance_km"], transport=_money(best["transport_cost"]),
                   fee=_money(best["mandi_fee"]), loading=_money(best["loading_cost"]),
                   spoil=_money(best.get("spoilage_cost", 0)),
                   net=_money(best["net_per_qtl"])))
    if qty:
        lines.append(t(L, "ls_total", qty=_qty_txt(qty, L), amt=_money(best["total_net_rs"])))
    others = res.get("top3", [])[1:]
    if others:
        lines.append(t(L, "ls_next"))
        for o in others:
            lines.append("- " + t(L, "ls_other", place=place(o), price=_money(o["live_price_rs_qtl"]),
                                  km=o["distance_km"], net=_money(o["net_per_qtl"])))
    if res.get("mandis_without_data"):
        lines.append(t(L, "ls_missing", names=", ".join(_n(m, L) for m in res["mandis_without_data"])))
    if res.get("mandis_not_reached"):
        lines.append(t(L, "ls_unreached", names=", ".join(_n(m, L) for m in res["mandis_not_reached"])))
    pred = res.get("prediction")
    if pred and pred.get("sell_local"):
        label = t(L, "pred_label_demo" if pred.get("data_source") == "synthetic" else "pred_label")
        lines.append(t(L, "ls_pred_local", label=label, origin=_n(origin, L)))
    elif pred:
        label = t(L, "pred_label_demo" if pred.get("data_source") == "synthetic" else "pred_label")
        lines.append(t(L, "ls_pred", label=label, mandi=_n(pred["sell_at"], L),
                       price=_money(pred["forecast_price_rs_qtl"]), days=_days(pred["days_ahead"], L)))
    if res.get("big_gap_mandis"):
        items = ", ".join(t(L, "ls_gap_item", mandi=_n(g["mandi"], L), pred=_money(g["predicted_price_rs_qtl"]),
                            live=_money(g["live_price_rs_qtl"]), gap=f"{g['gap_pct']:+g}")
                          for g in res["big_gap_mandis"])
        from chat_scope import gap_key
        lines.append(t(L, gap_key(), items=items))
    lines.append(t(L, "ls_footer"))
    return "\n".join(lines)


def _best_time(p, tools, results):
    L = p["lang"]
    origin, res = _recommendations(p, tools, results)
    bt = res.get("best_time_to_sell") if isinstance(res, dict) else None
    if not bt or not bt.get("advice"):
        # Timing table missing: fall back to the plain where-to-sell answer.
        tools.pop()
        results.pop()
        return _where_to_sell(p, tools, results)
    lines = []
    if p["origin_assumed"]:
        lines.append(t(L, "assume_origin", origin=_n(origin, L)))
    lines.append(t(L, "bt_head", crop=_n(p["crop"], L), origin=_n(origin, L),
                   advice=translate_advice(bt["advice"], L)))
    from chat_cards import local_sale
    local = local_sale(res)
    try:
        bt_loss = float(bt.get("expected_profit")) < 0
    except (TypeError, ValueError):
        bt_loss = False
    if local or bt_loss:
        # No day and no mandi beats selling at the origin now: say so instead of "Delhi, -₹557".
        price = local["price_rs_qtl"] if local else None
        if price is None:
            price = next((o["buy_price_rs_qtl"] for o in res.get("options", [])), None)
        if price:
            lines.append(t(L, "local_time", origin=_n(origin, L), price=_money(price)))
            if p["quantity_qtl"]:
                lines.append(t(L, "local_total", qty=_qty_txt(p["quantity_qtl"], L),
                               amt=_money(round(float(price) * p["quantity_qtl"], 2))))
            lines += _timing(p, origin, tools, results)
            return _footer(lines, L)
    if bt.get("best_sell_date"):
        lines.append(t(L, "bt_date", date=bt["best_sell_date"], mandi=_n(bt.get("best_sell_mandi", ""), L)))
    if bt.get("expected_profit") not in (None, ""):
        lines.append(t(L, "bt_profit", amt=_money(bt["expected_profit"])))
        if p["quantity_qtl"]:
            total = round(float(bt["expected_profit"]) * p["quantity_qtl"], 2)
            lines.append(t(L, "bt_total", qty=_qty_txt(p["quantity_qtl"], L), amt=_money(total)))
    lines += _timing(p, origin, tools, results)
    return _footer(lines, L)


def _timing(p, origin, tools, results) -> list:
    """'Sell today or wait?' lines (sell_timing.py); empty when the timing data is missing."""
    try:
        from sell_timing import timing_lines, tool_get_sell_timing
        res = tool_get_sell_timing(p["crop"], origin)
        if "error" in res:
            return []
        tools.append("get_sell_timing")
        results.append({"tool": "get_sell_timing", "args": {"crop": p["crop"], "origin_mandi": origin},
                        "result": res})
        return timing_lines(res, p["lang"], _money)
    except Exception as e:
        import logging
        logging.warning(f"timing section skipped: {e}")
        return []


def _cost(p, tools, results):
    """'Cost to Delhi?': itemised costs for the route, from the recommendation row + profit calculator."""
    L = p["lang"]
    if not p["sell_mandi"]:
        return _where_to_sell(p, tools, results)
    origin, rec = _recommendations(p, tools, results)
    opt = next((o for o in rec.get("options", []) if o["sell_at"] == p["sell_mandi"]), None)
    if not opt or rec.get("origin_mandi") != origin:
        return t(L, "pm_none", crop=_n(p["crop"], L), origin=_n(origin, L), mandi=_n(p["sell_mandi"], L))
    from chat_engine import tool_calculate_profit
    args = {"crop": p["crop"], "buy_price": opt["buy_price_rs_qtl"], "sell_price": opt["forecast_price_rs_qtl"],
            "distance_km": opt["distance_km"], "days_held": opt["days_held"],
            "origin_mandi": origin, "sell_mandi": opt["sell_at"]}
    res = tool_calculate_profit(**args)
    tools.append("calculate_profit")
    results.append({"tool": "calculate_profit", "args": args, "result": res})
    if "error" in res:
        return t(L, "profit_err")
    lines = []
    if p["origin_assumed"]:
        lines.append(t(L, "assume_origin", origin=_n(origin, L)))
    pword = _profit_word(res["net_profit_per_qtl"], L)
    lines += [
        t(L, "cost_head", crop=_n(p["crop"], L), mandi=_n(res["sell_mandi"], L), origin=_n(origin, L),
          buy=_money(res["buy_price"]), sell=_money(res["sell_price"])),
        t(L, "pc_transport", km=f"{res['distance_km']:g}", amt=_money(res["transport_cost"])),
        t(L, "pc_fee", amt=_money(res["mandi_fee"])),
        t(L, "pc_loading", amt=_money(res["loading_unloading_cost"])),
        t(L, "pc_shrink", amt=_money(res["shrinkage_loss"])),
        t(L, "pc_holding", days=_days(res["days_held"], L), amt=_money(res["holding_cost"])),
    ]
    total_cost = round(sum(float(res.get(k) or 0) for k in (
        "transport_cost", "mandi_fee", "loading_unloading_cost", "shrinkage_loss", "holding_cost")), 2)
    lines.append(t(L, "cost_total", amt=_money(total_cost)))
    lines.append(t(L, "pc_net", pword_cap=pword[:1].upper() + pword[1:], amt=_money(abs(res["net_profit_per_qtl"]))))
    if p["quantity_qtl"]:
        lines.append(_total_line(res["net_profit_per_qtl"], p["quantity_qtl"], L))
    lines += _local_note(origin, opt["buy_price_rs_qtl"], res["net_profit_per_qtl"], L)
    return _footer(lines, L)


def _forecast(p, tools, results):
    L = p["lang"]
    if not p["sell_mandi"]:
        return _where_to_sell(p, tools, results)
    from chat_engine import tool_get_price_forecast
    res = tool_get_price_forecast(p["crop"], p["sell_mandi"])
    tools.append("get_price_forecast")
    results.append({"tool": "get_price_forecast",
                    "args": {"crop": p["crop"], "mandi": p["sell_mandi"]}, "result": res})
    crop, mandi = _n(p["crop"], L), _n(p["sell_mandi"], L)
    if "error" in res:
        return t(L, "no_forecast", crop=crop, mandi=mandi)
    lines = [t(L, "fc_head", crop=crop, mandi=mandi)]
    if "current_price_rs_qtl" in res:
        lines.append(t(L, "fc_current", amt=_money(res["current_price_rs_qtl"])))
    lines.append(t(L, "fc_forecast", amt=_money(res["forecast_price_rs_qtl"]),
                   days=_days(res.get("days_ahead", 3), L)))
    if "buy_price_rs_qtl" in res:
        lines.append(t(L, "fc_buy", amt=_money(res["buy_price_rs_qtl"])))
    return _footer(lines, L)


def _profit(p, tools, results):
    L = p["lang"]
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
        return t(L, "profit_err")
    lines = []
    if p["origin_assumed"]:
        lines.append(t(L, "assume_origin", origin=_n(origin, L)))
    if not p["sell_mandi"]:
        lines.append(t(L, "assume_sell", mandi=_n(sell_mandi, L)))
    pword = _profit_word(res["net_profit_per_qtl"], L)
    lines += [
        t(L, "pc_head", crop=_n(p["crop"], L), buy=_money(res["buy_price"]), sell=_money(res["sell_price"]),
          origin=_n(origin, L), mandi=_n(res["sell_mandi"], L)),
        t(L, "pc_diff", amt=_money(res["revenue_per_qtl"])),
        t(L, "pc_transport", km=f"{res['distance_km']:g}", amt=_money(res["transport_cost"])),
        t(L, "pc_fee", amt=_money(res["mandi_fee"])),
        t(L, "pc_loading", amt=_money(res["loading_unloading_cost"])),
        t(L, "pc_shrink", amt=_money(res["shrinkage_loss"])),
        t(L, "pc_holding", days=_days(res["days_held"], L), amt=_money(res["holding_cost"])),
        t(L, "pc_net", pword_cap=pword[:1].upper() + pword[1:],
          amt=_money(abs(res["net_profit_per_qtl"]))),
    ]
    if p["quantity_qtl"]:
        lines.append(_total_line(res["net_profit_per_qtl"], p["quantity_qtl"], L))
    return _footer(lines, L)


def _profit_for_mandi(p, tools, results):
    L = p["lang"]
    origin, res = _recommendations(p, tools, results)
    opt = next((o for o in res.get("options", []) if o["sell_at"] == p["sell_mandi"]), None)
    if not opt:
        return t(L, "pm_none", crop=_n(p["crop"], L), origin=_n(origin, L), mandi=_n(p["sell_mandi"], L))
    lines = []
    if p["origin_assumed"]:
        lines.append(t(L, "assume_origin", origin=_n(origin, L)))
    lines.append(t(L, "pm_line", crop=_n(p["crop"], L), origin=_n(origin, L), mandi=_n(opt["sell_at"], L),
                   price=_money(opt["forecast_price_rs_qtl"]), km=opt["distance_km"],
                   days=_days(opt["days_held"], L), pword=_profit_word(opt["net_profit_per_qtl"], L),
                   profit=_money(abs(opt["net_profit_per_qtl"]))))
    if p["quantity_qtl"]:
        lines.append(_total_line(opt["net_profit_per_qtl"], p["quantity_qtl"], L))
    lines += _local_note(origin, opt["buy_price_rs_qtl"], opt["net_profit_per_qtl"], L)
    return _footer(lines, L)


def _model_info(p, tools, results):
    L = p["lang"]
    from chat_engine import tool_get_model_info
    res = tool_get_model_info()
    tools.append("get_model_info")
    results.append({"tool": "get_model_info", "args": {}, "result": res})
    if "error" in res:
        return t(L, "model_err")
    try:
        rmse = _money(res["rmse_rs_qtl"])
    except (TypeError, ValueError):
        rmse = f"₹{res['rmse_rs_qtl']}"
    lines = [
        t(L, "model_head", name=res["best_model"]),
        t(L, "model_rmse", amt=rmse),
        t(L, "model_r2", r2=res["r2_score"]),
    ]
    if res.get("mape_pct") not in (None, "", "N/A"):
        try:
            mape = f"{float(res['mape_pct']):.1f}"
        except (TypeError, ValueError):
            mape = res["mape_pct"]
        lines.append(t(L, "model_mape", p=mape))
    if res.get("pick_accuracy_pct") not in (None, "", "N/A"):
        lines.append(t(L, "model_pick", p=res["pick_accuracy_pct"]))
    return _footer(lines, L)


def _live_price(p, tools, results):
    L = p["lang"]
    from chat_engine import tool_get_live_price
    mandi = p["mandi"]
    args = {"crop": p["crop"]} | ({"mandi": mandi} if mandi else {})
    res = tool_get_live_price(**args)
    tools.append("get_live_price")
    results.append({"tool": "get_live_price", "args": args, "result": res})
    crop = _n(p["crop"], L)
    if "error" in res:
        return t(L, "live_err", crop=crop)

    live = res.get("live", {})
    lm = _n(mandi, L) if mandi else None
    lines = [t(L, "live_head_m", crop=crop, mandi=lm) if mandi else t(L, "live_head", crop=crop)]
    if live.get("available"):
        lines.append(t(L, "live_real", date=live["arrival_date"]))
        rows = live["prices"]
        for r in rows[:8]:
            place = (r["market"] if r["main_market"]
                     else t(L, "live_district", market=r["market"], mandi=_n(r["mandi"], L)))
            if not mandi:
                place = f"{_n(r['mandi'], L)}: {place}"
            rng = ("" if r["min_price_rs_qtl"] == r["max_price_rs_qtl"] else
                   t(L, "live_range", lo=_money(r["min_price_rs_qtl"]), hi=_money(r["max_price_rs_qtl"])))
            lines.append(f"- {place}: **{_money(r['modal_price_rs_qtl'])}/{t(L, 'u')}**{rng}")
        if len(rows) > 8:
            lines.append(t(L, "live_more", n=len(rows) - 8))
        if mandi and not any(r["main_market"] for r in rows):
            lines.append(t(L, "live_district_note", mandi=lm))
        if not mandi and live.get("mandis_without_data"):
            lines.append(t(L, "live_missing", names=", ".join(_n(m, L) for m in live["mandis_without_data"])))
    else:
        lines.append(t(L, "live_none_m", crop=crop, mandi=lm) if mandi else t(L, "live_none", crop=crop))
        if live.get("api_ok") is False:
            lines.append(t(L, "live_api_down"))

    pred = res.get("predicted")
    if pred and pred.get("forecast_price_rs_qtl") is not None:
        label = t(L, "pred_label_demo" if pred.get("data_source") == "synthetic" else "pred_label")
        lines.append(t(L, "live_pred", label=label, amt=_money(pred["forecast_price_rs_qtl"]),
                       days=_days(pred.get("days_ahead", 3), L)))
        if pred.get("data_source") == "synthetic":
            lines.append(t(L, "live_pred_synth"))
        lines.append(t(L, "disclaimer"))
    elif not mandi:
        lines.append(t(L, "live_ask_mandi"))
    return "\n".join(lines)


def overview_mandi(message: str, history: list | None) -> str:
    """Mandi for a mandi-overview question: named in the message, else from the conversation, else Amritsar."""
    named = find_mandis(message)
    if named:
        return named[0]
    m = _from_history(history, lambda txt: (find_mandis(txt) or [None])[0],
                      lambda txt: (_one(find_mandis(txt)) or [None])[0])
    return m or DEFAULT_BUY_MANDI


def _overview(p, message, history, tools, results):
    """All crops at one mandi with price, date and source (mandi_overview.py)."""
    import mandi_overview
    mandi = overview_mandi(message, history)
    res = mandi_overview.tool_get_mandi_overview(mandi)
    tools.append("get_mandi_overview")
    results.append({"tool": "get_mandi_overview", "args": {"mandi": mandi}, "result": res})
    focus = "costly" if mandi_overview.asks_costly(message) else None
    return mandi_overview.build_reply(res, p["lang"], focus)


_HANDLERS = {
    "live_price": _live_price,
    "mandi_profit": _profit_for_mandi,
    "where_to_sell": _sell_today,
    "best_time": _best_time,
    "forecast": _forecast,
    "profit": _profit,
    "cost": _cost,
    "model_info": _model_info,
}


def answer(message: str, history: list | None = None, lang: str = "en", override: dict | None = None) -> dict:
    """
    Answer a farmer's message without any LLM, in `lang` ('en' | 'hi' | 'pa').
    `override` = farmer-mode form values {"crop", "origin_mandi", "quantity_qtl"}.

    Returns {"reply", "tools_used", "tool_results", "parsed"}.
    """
    lang = norm_lang(lang)
    tools, results = [], []
    scoped = None if override else scope_check(message, lang)
    if scoped:
        return {"reply": scoped, "tools_used": [], "tool_results": [], "parsed": {}}

    p = parse(message, history, lang, override)
    intent = p["intent"]
    if intent == "model_info":
        reply = _model_info(p, tools, results)
    elif intent == "mandi_overview":
        reply = _overview(p, message, history, tools, results)
    elif intent == "msp":
        import general_chat
        reply = general_chat.msp_reply((find_crops(message) or [None])[0], lang)
    elif intent in ("greeting", "thanks", "help_me", "general"):
        import general_chat
        reply, _ = general_chat.capability_reply(intent, lang, history)
    elif intent == "nearby" and not p["crop"]:
        import general_chat
        center = next((m for m in find_mandis(message) if m in SUPPORTED_BUY_MANDIS), None)
        reply = general_chat.nearest_no_crop_reply(center or p["origin_mandi"] or DEFAULT_BUY_MANDI, lang)
    elif not p["crop"]:
        # Greeting, thanks, "what can you do?", off-topic or unclear: what AgriBot can do + 3 examples.
        import general_chat
        kind = intent if intent in general_chat.GENERAL_INTENTS else "general"
        reply, _ = general_chat.capability_reply(kind, lang, history)
    else:
        try:
            # No current data for the crop at the farmer's mandi, or "nearest mandi?": walk the
            # fallback chain (nearest_mandi.py) instead of dead-ending on "no data".
            import nearest_mandi
            center = nearest_mandi.fallback_center(p, message)
            if center:
                reply = nearest_mandi.answer(p, center, history, tools, results)
            else:
                reply = _HANDLERS[p["intent"]](p, tools, results)
        except Exception as e:  # never let the offline bot crash the chat
            import logging
            logging.exception(f"offline_bot handler failed: {e}")
            reply = t(lang, "generic_err")
    return {"reply": reply, "tools_used": tools, "tool_results": results, "parsed": p}
