"""
money_target.py
===============
"Mujhe 2 lakh chahiye, kitna aloo bechna padega?" (2026-12-07): quintals needed = amount / best net per quintal.

  parse_money_target(message) -> amount in Rs, or None
      An amount ("2 lakh", "50,000", "1 लाख", "ਡੇਢ ਲੱਖ", "50 hazar", "Rs 80000") together with a "need / for"
      word ("chahiye", "need", "के लिए", "ਚਾਹੀਦੇ", "ਲਈ" ...).

  tool_quantity_for_amount(crop, amount_rs, origin_mandi="Amritsar")
      sell_advisor.tool_get_best_sale at the quantity it leads to (the vehicle tier depends on the load, so the
      quantity is worked out again until it settles), then quintals = amount / net in hand per quintal, rounded
      up to 0.1. Also the quintals when selling locally, and for wheat at the MSP.
"""

from __future__ import annotations

import math
import re

MIN_AMOUNT, MAX_AMOUNT = 1000, 10 ** 8
_WORD_NUM = {"aadha": 0.5, "adha": 0.5, "ek": 1, "dedh": 1.5, "dhai": 2.5, "do": 2, "teen": 3, "char": 4, "chaar": 4,
             "paanch": 5, "panch": 5, "das": 10, "एक": 1, "डेढ़": 1.5, "डेढ": 1.5, "ढाई": 2.5, "दो": 2, "तीन": 3,
             "चार": 4, "पांच": 5, "पाँच": 5, "दस": 10, "ਇੱਕ": 1, "ਇਕ": 1, "ਡੇਢ": 1.5, "ਢਾਈ": 2.5, "ਦੋ": 2, "ਤਿੰਨ": 3,
             "ਚਾਰ": 4, "ਪੰਜ": 5, "ਦਸ": 10}
_SCALE = [(r"lakhs?|lacs?|lac|लाख|ਲੱਖ|ਲਖ", 100000), (r"hazaa?r|hajaa?r|thousand|हज़ार|हजार|ਹਜ਼ਾਰ|ਹਜਾਰ", 1000)]
_NUM = r"(\d+(?:\.\d+)?|" + "|".join(sorted((re.escape(w) for w in _WORD_NUM), key=len, reverse=True)) + r")"
_RUPEE_RE = re.compile(r"(?:₹|rs\.?|inr)\s*(\d+(?:\.\d+)?)|(\d+(?:\.\d+)?)\s*(?:rupaye|rupaiye|rupees?|rupay|रुपये|रुपए|ਰੁਪਏ|ਰੁਪਈਏ)")
_PLAIN_RE = re.compile(r"(?<![\w.])(\d{4,})(?![\w.])")
NEED_WORDS = ["chahiye", "chahie", "chaiye", "chahiyen", "chahida", "chahide", "chaahida", "need", "needed", "want",
              "ke liye", "ke lie", "kamana", "kamane", "kamani", "jodna", "jodne", "target",
              "चाहिए", "चाहिये", "के लिए", "के लिये", "कमाने", "ਚਾਹੀਦ", "ਲਈ", "ਕਮਾਉਣ"]


def _has(text, w):
    if w.isascii():
        return re.search(r"(?<![a-z])" + re.escape(w), text) is not None
    return w in text


def _num(tok: str) -> float:
    return float(_WORD_NUM.get(tok, tok))


def parse_amount(message: str):
    from chat_scope import normalize_text
    low = normalize_text(message).replace(",", "")
    for pat, mult in _SCALE:
        m = re.search(r"(?<![\w.])" + _NUM + r"\s*(?:" + pat + r")(?![a-z])", low)
        if m:
            return _num(m.group(1)) * mult
    m = _RUPEE_RE.search(low)
    if m:
        return float(m.group(1) or m.group(2))
    m = _PLAIN_RE.search(low)
    if m:
        return float(m.group(1))
    return None


def parse_money_target(message: str):
    """The money the farmer needs (Rs), if the message asks how much to sell for it, else None."""
    from chat_scope import normalize_text
    low = normalize_text(message)
    if not any(_has(low, w) for w in NEED_WORDS):
        return None
    amt = parse_amount(message)
    if amt is None or not MIN_AMOUNT <= amt <= MAX_AMOUNT:
        return None
    if _PLAIN_RE.search(low.replace(",", "")) and amt < 5000 and not _RUPEE_RE.search(low):
        return None   # "1800 chahiye" is too small to be a money target without "rupaye"
    return round(amt, 2)


def _up(x: float) -> float:
    return math.ceil(round(x * 10, 6)) / 10


def tool_quantity_for_amount(crop: str, amount_rs: float, origin_mandi: str = "Amritsar") -> dict:
    """Quintals to sell for amount_rs at the best net price in hand (and locally; wheat also at the MSP)."""
    import cost_model
    import sell_advisor
    c, _, origin = sell_advisor._norm(crop, None, origin_mandi)
    if not c:
        return {"error": f"Crop '{crop}' is not supported. Use Potato, Onion, Tomato or Wheat."}
    try:
        amount = float(amount_rs)
    except (TypeError, ValueError):
        return {"error": "amount_rs must be a number of rupees."}
    if not MIN_AMOUNT <= amount <= MAX_AMOUNT:
        return {"error": "amount_rs must be between Rs 1,000 and Rs 10 crore."}
    qty, sale, best = sell_advisor.DEFAULT_QTY, None, None
    for _ in range(4):  # the vehicle tier depends on the load: settle the quantity
        sale = sell_advisor.tool_get_best_sale(c, qty, origin)
        best = sale.get("best") if isinstance(sale, dict) and "error" not in sale else None
        if not best or best["net_rs_qtl"] <= 0:
            break
        new = _up(amount / best["net_rs_qtl"])
        if abs(new - qty) < 0.5:
            qty = new
            break
        qty = new
    out = {"crop": c, "amount_rs": amount, "origin_mandi": origin, "best": None, "quintals_needed": None,
           "local": None, "source": "Agmarknet prices (live today, else last reported within 14 days) + project cost model"}
    if not best or best["net_rs_qtl"] <= 0:
        out["note"] = f"No recent {c} price that leaves money in hand."
        return out
    sale = sell_advisor.tool_get_best_sale(c, qty, origin)
    best = sale["best"]
    out["best"] = {k: best[k] for k in ("mandi", "market", "kind", "price_rs_qtl", "net_rs_qtl", "distance_km", "date")}
    out["quintals_needed"] = _up(amount / best["net_rs_qtl"])
    loc = sale.get("local")
    if loc and loc["net_rs_qtl"] > 0 and loc is not best:
        out["local"] = {k: loc[k] for k in ("mandi", "market", "kind", "price_rs_qtl", "net_rs_qtl", "date")}
        out["local"]["quintals_needed"] = _up(amount / loc["net_rs_qtl"])
    if c == "Wheat":
        import nearest_mandi as nm
        at_msp = cost_model.trip_costs(c, nm.WHEAT_MSP_RS_QTL, qty, 0)["net_rs_qtl"]
        out["msp"] = {"msp_rs_qtl": nm.WHEAT_MSP_RS_QTL, "season": nm.WHEAT_MSP_SEASON, "net_rs_qtl": at_msp,
                      "quintals_needed": _up(amount / at_msp)}
    return out
