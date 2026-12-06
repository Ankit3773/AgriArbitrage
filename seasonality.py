"""
seasonality.py
==============
"Kis mahine pyaaz sabse mehenga hota hai?" / "December mein gehun bechun ya April tak rukun?" (2026-12-07).

  asks_season(message) -> "best_month" | "hold" | None
      best_month: "kis mahine / which month / ਕਿਹੜੇ ਮਹੀਨੇ", or "kab / ਕਦੋਂ" + "sabse / ਸਭ ਤੋਂ" (a habit, not a sale).
      hold: a month is named together with a sell / wait word ("April tak rukun?").
  month_in(message) -> the last month named (1-12), or None.

  tool_get_seasonality(crop, mandi=None)
      Average price by calendar month over 2023-2026 from data/processed/real_history.csv (Agmarknet history):
      the mean of each (mandi, year, month), then those means averaged per month. mandi=None = all our mandis
      together. Highest and lowest month with Rs, and each month's lowest / highest yearly average (spread).

  tool_hold_until(crop, month, origin_mandi="Amritsar", quantity_qtl=None)
      Sell today (sell_advisor.tool_get_best_sale: most money in hand now) or hold until the 15th of `month`:
      the later price is that month's 2023-2026 average (wheat: at least the MSP, procurement April-June),
      minus holding + storage loss for the days in between, 2 % fee and loading (cost_model.trip_costs).
      The uncertainty is the spread of that month's yearly averages (and for wheat: next season's MSP is not
      in the saved statement, so the saved one is used). One decision: "hold" only if even the lowest year
      beats selling today.

Every number comes from real_history.csv, the selling tools, msp_official.json or arithmetic on them.
"""

from __future__ import annotations

import re
from datetime import date

YEARS = (2023, 2024, 2025, 2026)
MIN_MONTHS = 6

MONTH_WORDS = {
    1: ["january", "janvari", "janwari", "जनवरी", "ਜਨਵਰੀ"],
    2: ["february", "farvari", "farwari", "फ़रवरी", "फरवरी", "ਫ਼ਰਵਰੀ", "ਫਰਵਰੀ"],
    3: ["march", "मार्च", "ਮਾਰਚ"],
    4: ["april", "aprail", "aprel", "अप्रैल", "ਅਪ੍ਰੈਲ", "ਅਪਰੈਲ"],
    5: ["मई", "ਮਈ"],
    6: ["june", "joon", "जून", "ਜੂਨ"],
    7: ["july", "julai", "जुलाई", "ਜੁਲਾਈ"],
    8: ["august", "agast", "अगस्त", "ਅਗਸਤ"],
    9: ["september", "sitambar", "सितंबर", "सितम्बर", "ਸਤੰਬਰ"],
    10: ["october", "aktubar", "aktoobar", "अक्टूबर", "अक्तूबर", "ਅਕਤੂਬਰ"],
    11: ["november", "navambar", "नवंबर", "नवम्बर", "ਨਵੰਬਰ"],
    12: ["december", "disambar", "dismbar", "दिसंबर", "दिसम्बर", "ਦਸੰਬਰ"],
}
SEASON_WORDS = ["kis mahine", "kis mahina", "kaun se mahine", "kaunse mahine", "konse mahine", "kon se mahine",
                "kaun sa mahina", "kis month", "which month", "what month", "best month", "kis season", "which season",
                "किस महीने", "कौन से महीने", "कौनसे महीने", "कौन सा महीना", "किस मौसम",
                "ਕਿਹੜੇ ਮਹੀਨੇ", "ਕਿਸ ਮਹੀਨੇ", "ਕਿਹੜਾ ਮਹੀਨਾ", "ਕਿਹੜੀ ਰੁੱਤ"]
WHEN = ["kab", "when", "कब", "ਕਦੋਂ", "ਕਦ"]
SUPER = ["sabse", "sab se", "most", "highest", "lowest", "costliest", "cheapest", "peak", "सबसे", "ਸਭ ਤੋਂ", "ਸਭ ਤੋ"]
SELL_WAIT = ["bech", "vech", "sell", "ruk", "wait", "rakh", "hold", "store", "बेच", "रुक", "रख", "ਵੇਚ", "ਰੁਕ", "ਰੱਖ"]


def _has(text: str, word: str) -> bool:
    if word.isascii():
        return re.search(r"(?<![a-z])" + re.escape(word), text) is not None
    return word in text


def _months_named(low: str) -> list:
    hits = []
    for m, words in MONTH_WORDS.items():
        for w in words:
            pat = r"(?<![a-z])" + re.escape(w) + r"(?![a-z])" if w.isascii() else re.escape(w)
            for x in re.finditer(pat, low):
                hits.append((x.start(), m))
    return [m for _, m in sorted(hits)]


def month_in(message: str):
    from chat_scope import normalize_text
    named = _months_named(normalize_text(message))
    return named[-1] if named else None


def asks_season(message: str):
    from chat_scope import normalize_text
    low = normalize_text(message)
    if any(_has(low, w) for w in SEASON_WORDS):
        return "best_month"
    if any(_has(low, w) for w in WHEN) and any(_has(low, w) for w in SUPER) and not any(
            _has(low, w) for w in ("bech", "vech", "sell", "बेच", "ਵੇਚ")):
        return "best_month"
    named = _months_named(low)
    if named and any(_has(low, w) for w in SELL_WAIT):
        return "hold"
    return None


# ── Seasonality from real history ────────────────────────────────────────────
def _month_means(crop: str, mandi: str | None) -> dict:
    """{month: {year: mean of the (mandi, year, month) means}} from real_history.csv."""
    import price_trend
    hist = price_trend._real_history()
    per = {}   # (mandi, year, month) -> [prices]
    for (c, m), daily in hist.items():
        if c != crop or (mandi and m != mandi):
            continue
        for d, p in daily.items():
            if d.year in YEARS:
                per.setdefault((m, d.year, d.month), []).append(p)
    out = {}
    for (m, y, mo), ps in per.items():
        out.setdefault(mo, {}).setdefault(y, []).append(sum(ps) / len(ps))
    return {mo: {y: sum(v) / len(v) for y, v in ys.items()} for mo, ys in out.items()}


def tool_get_seasonality(crop: str, mandi: str = None) -> dict:
    """Average price by calendar month (2023-2026, Agmarknet history), highest and lowest month."""
    from chat_scope import SUPPORTED_BUY_MANDIS, SUPPORTED_SELL_MANDIS, canonical_crop, canonical_mandi
    c = canonical_crop(crop)
    if not c:
        return {"error": f"Crop '{crop}' is not supported. Use Potato, Onion, Tomato or Wheat."}
    m = canonical_mandi(mandi, list(SUPPORTED_BUY_MANDIS) + list(SUPPORTED_SELL_MANDIS)) if mandi else None
    by_month = _month_means(c, m)
    if len(by_month) < MIN_MONTHS and m:  # too little at one mandi: all mandis together
        m, by_month = None, _month_means(c, None)
    if len(by_month) < MIN_MONTHS:
        return {"error": f"Not enough price history for {c} to show a pattern by month."}
    months = []
    for mo in sorted(by_month):
        yearly = by_month[mo]
        months.append({"month": mo, "avg_rs_qtl": round(sum(yearly.values()) / len(yearly)),
                       "low_year_rs_qtl": round(min(yearly.values())), "high_year_rs_qtl": round(max(yearly.values())),
                       "years": sorted(yearly)})
    hi = max(months, key=lambda x: x["avg_rs_qtl"])
    lo = min(months, key=lambda x: x["avg_rs_qtl"])
    return {"crop": c, "mandi": m or "all", "years": list(YEARS), "months": months, "highest": hi, "lowest": lo,
            "source": "Agmarknet history (data.gov.in), data/processed/real_history.csv: mean of each mandi's "
                      "monthly average, " + ("all our mandis together" if not m else m)}


def _target_date(month: int, today: date) -> date:
    year = today.year if month > today.month else today.year + 1
    return date(year, month, 15)


def tool_hold_until(crop: str, month: int, origin_mandi: str = "Amritsar", quantity_qtl: float = None) -> dict:
    """Sell today vs hold until `month` (its 2023-2026 average; wheat at least the MSP), after holding costs."""
    import cost_model
    import nearest_mandi as nm
    import sell_advisor
    c, q, origin = sell_advisor._norm(crop, quantity_qtl, origin_mandi)
    if not c:
        return {"error": f"Crop '{crop}' is not supported. Use Potato, Onion, Tomato or Wheat."}
    try:
        month = int(month)
    except (TypeError, ValueError):
        return {"error": "month must be 1-12."}
    if not 1 <= month <= 12:
        return {"error": "month must be 1-12."}
    today = nm._today()
    if month == today.month:
        return {"error": "That is this month: ask where to sell today."}
    when = _target_date(month, today)
    days = (when - today).days
    qty = q or sell_advisor.DEFAULT_QTY
    sale = sell_advisor.tool_get_best_sale(c, qty, origin)
    now = sale.get("best") if isinstance(sale, dict) and "error" not in sale else None
    season = tool_get_seasonality(c)
    row = next((x for x in season.get("months") or [] if x["month"] == month), None) if "error" not in season else None
    out = {"crop": c, "origin_mandi": origin, "quantity_qtl": qty, "month": month, "until": when.isoformat(),
           "days": days, "now": now, "local": sale.get("local") if isinstance(sale, dict) else None,
           "season_avg_rs_qtl": row["avg_rs_qtl"] if row else None,
           "season_range_rs_qtl": [row["low_year_rs_qtl"], row["high_year_rs_qtl"]] if row else None,
           "msp": None, "assumptions": cost_model.WAIT_ASSUMPTIONS if hasattr(cost_model, "WAIT_ASSUMPTIONS") else None,
           "source": "Agmarknet prices + history 2023-2026 (data.gov.in) + project cost model"}
    later_price, basis = (row["avg_rs_qtl"], "season_avg") if row else (None, None)
    lo_price = row["low_year_rs_qtl"] if row else None
    if c == "Wheat" and nm.WHEAT_MSP_RS_QTL:
        procurement = month in (4, 5, 6)
        out["msp"] = {"msp_rs_qtl": nm.WHEAT_MSP_RS_QTL, "season": nm.WHEAT_MSP_SEASON, "procurement_month": procurement,
                      "note": "Next season's MSP is not in the saved statement; the saved MSP is used."}
        if procurement and (later_price is None or nm.WHEAT_MSP_RS_QTL >= later_price):
            later_price, basis = nm.WHEAT_MSP_RS_QTL, "msp"
        if procurement:
            lo_price = max(lo_price or 0, nm.WHEAT_MSP_RS_QTL)
    if later_price is None:
        out.update(decision="no_data", reason="no price history for that month")
        return out
    later = cost_model.trip_costs(c, later_price, qty, 0, days)
    worst = cost_model.trip_costs(c, lo_price, qty, 0, days) if lo_price else later
    out.update(later_price_rs_qtl=later_price, later_basis=basis, later_net_rs_qtl=later["net_rs_qtl"],
               later_worst_net_rs_qtl=worst["net_rs_qtl"], holding_rs_qtl=later["holding_rs_qtl"],
               storage_loss_rs_qtl=later["storage_loss_rs_qtl"],
               hold_cost_rs_qtl=round(later["holding_rs_qtl"] + later["storage_loss_rs_qtl"], 2),
               storage_loss_pct_per_day=cost_model.STORAGE_LOSS_PCT_PER_DAY.get(c, 0.0))
    if not now:
        out.update(decision="no_price_now", reason="no recent price today")
        return out
    gain = round(later["net_rs_qtl"] - now["net_rs_qtl"], 2)
    out["gain_rs_qtl"] = gain
    if worst["net_rs_qtl"] > now["net_rs_qtl"]:
        out.update(decision="hold", reason="even the lowest year beats today")
    elif gain > 0:
        out.update(decision="sell_now", reason="gain within the year-to-year spread")
    else:
        out.update(decision="sell_now", reason="holding loses")
    return out
