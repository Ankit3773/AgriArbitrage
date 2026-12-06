"""
offer_check.py
==============
"Vyapari 1800 de raha hai aloo ka, sahi hai?" (2026-12-07): is a trader's / arhtiya's offer fair?

  asks_offer(message) -> the offered Rs/qtl, or None
      An offer = a price number plus an offer verb ("de raha", "offer", "दे रहा", "ਦੇ ਰਿਹਾ" ...), or a trader word
      ("vyapari", "आढ़ती", "ਆੜ੍ਹਤੀ" ...) plus a "fair?" word ("sahi", "theek", "kam", "ਠੀਕ" ...). An arhtiya word
      with a number and "de raha" is an OFFER, not a commission question.

  tool_check_offer(crop, offer_rs_qtl, mandi=None, origin_mandi="Amritsar", quantity_qtl=None)
      The offer against the latest price at that mandi (market_tools.tool_get_price: live today, else the last
      reported price; one older than sell_advisor.FRESH_DAYS is not used as the yardstick), and against the most
      money in hand anywhere (sell_advisor.tool_get_best_sale, after freight, 2 % fee, loading, transit loss).
      verdict: fair (within FAIR_PCT of the price), low or high, with the gap in Rs/qtl. Wheat adds the MSP.

Every number in the output is the farmer's offer, a price from those tools, a cost-model constant or
arithmetic on them (rule 6).
"""

from __future__ import annotations

import logging
import re

FAIR_PCT = 3.0            # within 3 % of the mandi price = fair (mandi prices move more than that in a day)
MIN_OFFER, MAX_OFFER = 50, 50000   # Rs per quintal

TRADER_WORDS = ["vyapari", "vyapaari", "vyaapari", "byapari", "beopari", "trader", "buyer", "kharidar", "khareedar",
                "aadhti", "aadhati", "aarhti", "arhti", "arhtiya", "arhatiya", "aadhtiya", "seth", "dalal",
                "व्यापारी", "बेपारी", "आढ़ती", "आढ़तिया", "आढती", "खरीदार", "ख़रीदार", "सेठ", "दलाल",
                "ਵਪਾਰੀ", "ਬਪਾਰੀ", "ਆੜ੍ਹਤੀ", "ਆੜਤੀ", "ਆੜ੍ਹਤੀਆ", "ਖਰੀਦਦਾਰ", "ਸੇਠ", "ਦਲਾਲ"]
OFFER_VERBS = ["de raha", "de rha", "de rahe", "de rahi", "de ri", "de diya", "offer", "bol raha", "bol rha",
               "laga raha", "lga raha", "lagaya", "dene ko", "dene ki",
               "दे रहा", "दे रहे", "दे रही", "बोल रहा", "लगा रहा", "लगाया", "देने को",
               "ਦੇ ਰਿਹਾ", "ਦੇ ਰਹੇ", "ਦੇ ਰਹੀ", "ਦਿੰਦਾ", "ਬੋਲ ਰਿਹਾ", "ਲਾ ਰਿਹਾ", "ਲਾਇਆ"]
FAIR_WORDS = ["sahi", "theek", "thik", "fair", "kam", "low", "ok", "accha", "achha", "jyada", "zyada",
              "सही", "ठीक", "कम", "ज़्यादा", "ज्यादा", "ਠੀਕ", "ਸਹੀ", "ਘੱਟ", "ਵੱਧ"]


def _has(text: str, word: str) -> bool:
    if word.isascii():
        return re.search(r"(?<![a-z])" + re.escape(word), text) is not None
    return word in text


def asks_offer(message: str):
    """The offered price (Rs/qtl) if the message asks about a trader's offer, else None."""
    from chat_scope import normalize_text
    from intent_router import parse_prices
    low = normalize_text(message).replace(",", "")
    prices = [p for p in parse_prices(low) if MIN_OFFER <= p <= MAX_OFFER]
    if not prices:
        return None
    verb = any(_has(low, w) for w in OFFER_VERBS)
    trader = any(_has(low, w) for w in TRADER_WORDS)
    fair_q = any(_has(low, w) for w in FAIR_WORDS)
    if verb or (trader and fair_q):
        return prices[0]
    return None


def _fresh(p) -> bool:
    import sell_advisor
    return p.get("source") == "live" or (p.get("days_old") is not None and p["days_old"] <= sell_advisor.FRESH_DAYS)


def tool_check_offer(crop: str, offer_rs_qtl: float, mandi: str = None, origin_mandi: str = "Amritsar",
                     quantity_qtl: float = None) -> dict:
    """Is a trader's offer fair? Offer vs the latest price at that mandi and vs the most money in hand elsewhere."""
    import cost_model
    import market_tools
    import sell_advisor
    from chat_scope import SUPPORTED_BUY_MANDIS, SUPPORTED_SELL_MANDIS, canonical_mandi
    c, q, origin = sell_advisor._norm(crop, quantity_qtl, origin_mandi)
    if not c:
        return {"error": f"Crop '{crop}' is not supported. Use Potato, Onion, Tomato or Wheat."}
    try:
        offer = float(offer_rs_qtl)
    except (TypeError, ValueError):
        return {"error": "offer_rs_qtl must be a price in Rs per quintal."}
    if not MIN_OFFER <= offer <= MAX_OFFER:
        return {"error": f"An offer of Rs {offer:g}/qtl does not look like a price per quintal."}
    m = canonical_mandi(mandi, list(SUPPORTED_BUY_MANDIS) + list(SUPPORTED_SELL_MANDIS)) if mandi else None
    m = m or origin
    qty = q or sell_advisor.DEFAULT_QTY

    try:
        res = market_tools.tool_get_price(c, m)
    except Exception as e:  # one failing feed never blocks the answer
        logging.warning(f"[offer_check] price {c}@{m} failed: {e}")
        res = {}
    prices = [p for p in (res.get("prices") or []) if p.get("price_rs_qtl")]
    at_mandi = prices[0] if prices else None
    sale = sell_advisor.tool_get_best_sale(c, qty, origin)
    best = sale.get("best") if isinstance(sale, dict) and "error" not in sale else None

    out = {"crop": c, "offer_rs_qtl": offer, "mandi": m, "origin_mandi": origin, "quantity_qtl": qty,
           "fair_pct": FAIR_PCT, "at_mandi": None, "at_mandi_stale": None, "reference": None, "verdict": None,
           "best_elsewhere": None,
           "source": "Agmarknet (data.gov.in) prices: live today, else last reported within "
                     f"{sell_advisor.FRESH_DAYS} days; costs from the project cost model"}
    if at_mandi:
        row = {"mandi": m, "market": at_mandi["market"], "price_rs_qtl": at_mandi["price_rs_qtl"],
               "date": at_mandi["date"], "source": at_mandi["source"],
               "min_rs_qtl": at_mandi.get("min_rs_qtl"), "max_rs_qtl": at_mandi.get("max_rs_qtl")}
        if _fresh(at_mandi):
            out["at_mandi"] = row
        else:
            out["at_mandi_stale"] = row
    ref = out["at_mandi"]
    if not ref and best:  # no recent price at that mandi: the freshest yardstick nearby
        ref = {"mandi": best["mandi"], "market": best["market"], "price_rs_qtl": best["price_rs_qtl"],
               "date": best["date"], "source": best["source"], "kind": best.get("kind")}
    if ref:
        gap = round(offer - ref["price_rs_qtl"], 2)
        pct = round(gap / ref["price_rs_qtl"] * 100, 1) if ref["price_rs_qtl"] else 0.0
        out["reference"] = dict(ref, is_offer_mandi=ref["mandi"] == m and bool(out["at_mandi"]))
        out["gap_rs_qtl"], out["gap_pct"] = gap, pct
        out["verdict"] = "fair" if abs(pct) <= FAIR_PCT else ("low" if gap < 0 else "high")
    # what the offer leaves in hand (fee + loading, and freight if that mandi is not the farmer's own)
    km = 0 if m == origin else (cost_model.km_between(origin, m) or 0)
    in_hand = cost_model.trip_costs(c, offer, qty, km)
    out["offer_in_hand_rs_qtl"] = in_hand["net_rs_qtl"]
    if best:
        out["best_elsewhere"] = {"mandi": best["mandi"], "market": best["market"], "kind": best["kind"],
                                 "net_rs_qtl": best["net_rs_qtl"], "price_rs_qtl": best["price_rs_qtl"],
                                 "distance_km": best["distance_km"], "date": best["date"]}
        out["best_gain_rs_qtl"] = round(best["net_rs_qtl"] - in_hand["net_rs_qtl"], 2)
    if c == "Wheat":
        import nearest_mandi as nm
        out["msp"] = {"msp_rs_qtl": nm.WHEAT_MSP_RS_QTL, "season": nm.WHEAT_MSP_SEASON, "source": nm.WHEAT_MSP_SOURCE,
                      "offer_minus_msp_rs_qtl": round(offer - nm.WHEAT_MSP_RS_QTL, 2)}
    if not ref and not best:
        out["note"] = f"No recent {c} price in our mandis to compare the offer with."
    return out
