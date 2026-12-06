"""
multi_crop.py
=============
"Mere paas aloo bhi hai pyaaz bhi, pehle kaunsa bechun" / "10 quintal aloo aur 5 quintal tamatar, dono kahan
bechun" (2026-12-07): every crop in the message, each with its own quantity, never one dropped.

  crop_quantities(message) -> [(crop, quantity_qtl or None)] in the order named
      A quantity goes to the crop named right after it ("10 quintal aloo"), else the one right before it
      ("aloo 10 quintal").
  asks_several(message, crops) -> True when 2+ crops are named in a selling / which-first question, or each has a quantity.

  tool_compare_crops(crops=[{crop, quantity_qtl}], origin_mandi="Amritsar")
      sell_advisor.tool_get_best_sale per crop (most money in hand, local option), then which to sell first:
      the more perishable one (cost_model.STORAGE_LOSS_PCT_PER_DAY, at least twice the loss per day), else the
      one that gains more per quintal over selling locally.
"""

from __future__ import annotations

import re

FIRST_WORDS = ["pehle", "pahle", "first", "kaunsa", "kaun sa", "konsa", "kon sa", "which one", "dono", "donon",
               "both", "kis ko", "kisko", "पहले", "कौन सा", "कौनसा", "दोनों", "ਪਹਿਲਾਂ", "ਕਿਹੜੀ", "ਕਿਹੜਾ",
               "ਦੋਵੇਂ", "ਦੋਨੋ"]
SELL_WORDS = ["bech", "vech", "sell", "kahan", "kidhar", "बेच", "कहाँ", "कहां", "ਵੇਚ", "ਕਿੱਥੇ", "ਕਿਥੇ"]
PERISH_FACTOR = 2.0


def _has(text, w):
    if w.isascii():
        return re.search(r"(?<![a-z])" + re.escape(w), text) is not None
    return w in text


def _crop_spans(low: str) -> list:
    """[(start, end, crop)] for every exact mention of one of our crops."""
    from lang_data import CROP_SYNONYMS
    spans = []
    for crop, words in CROP_SYNONYMS.items():
        for w in sorted(words, key=len, reverse=True):
            pat = r"(?<![a-z])" + re.escape(w) + r"(?![a-z])" if w.isascii() else re.escape(w)
            for m in re.finditer(pat, low):
                if not any(s <= m.start() < e for s, e, _ in spans):
                    spans.append((m.start(), m.end(), crop))
    return sorted(spans)


def crop_quantities(message: str) -> list:
    import intent_router as ir
    from chat_scope import find_crops, find_mandis, normalize_text
    low = ir.spoken_numbers(normalize_text(message))
    spans = _crop_spans(low)
    order = []
    for _, _, c in spans:
        if c not in order:
            order.append(c)
    # typo-tolerant names ("tamater") the exact scan missed; a mandi name is never a crop ("amratsar" != tamatar)
    rest = " ".join(w for w in message.split() if not find_mandis(w))
    for c in find_crops(rest):
        if c not in order:
            order.append(c)
    qty = {}
    for rx, words in ((ir._QTY_RE, False), (ir._WORD_QTY_RE, True)):
        for m in rx.finditer(low):
            n = ir.NUMBER_WORDS[m.group(1)] if words else float(m.group(1))
            q = ir._to_qtl(float(n), m.group(2))
            if not q:
                continue
            after = [s for s in spans if s[0] >= m.end() and s[0] - m.end() <= 25]
            before = [s for s in spans if s[1] <= m.start() and m.start() - s[1] <= 25]
            gap = low[m.end():after[0][0]] if after else ""
            if after and before and re.search(r"[,;।]|\b(aur|and|te|or)\b|और|ਅਤੇ|ਤੇ", gap):
                target = before[-1]   # "aloo 20 quintal, pyaz 5 quintal": the number closes the crop before it
            else:
                target = after[0] if after else (before[-1] if before else None)
            if target and target[2] not in qty:
                qty[target[2]] = q
    return [(c, qty.get(c)) for c in order]


def asks_several(message: str, crops: list) -> bool:
    from chat_scope import normalize_text
    if len(crops) < 2 or len(crop_quantities(message)) < 2:
        return False
    low = normalize_text(message)
    if any(_has(low, w) for w in FIRST_WORDS) or any(_has(low, w) for w in SELL_WORDS):
        return True
    cq = crop_quantities(message)          # "aloo 20 quintal, pyaz 5 quintal": every crop has its own quantity
    return len(cq) >= 2 and all(q for _, q in cq)


def tool_compare_crops(crops: list, origin_mandi: str = "Amritsar") -> dict:
    """Best sale for each crop and which to sell first (more perishable, else the bigger gain over local)."""
    import cost_model
    import sell_advisor
    items = []
    for it in crops or []:
        if isinstance(it, (list, tuple)):
            it = {"crop": it[0], "quantity_qtl": it[1] if len(it) > 1 else None}
        c, q, origin = sell_advisor._norm(it.get("crop"), it.get("quantity_qtl"), origin_mandi)
        if not c or any(x["crop"] == c for x in items):
            continue
        sale = sell_advisor.tool_get_best_sale(c, q, origin)
        ok = isinstance(sale, dict) and "error" not in sale and sale.get("best")
        best, loc = (sale["best"], sale.get("local")) if ok else (None, None)
        items.append({"crop": c, "quantity_qtl": q or sell_advisor.DEFAULT_QTY, "quantity_given": q is not None,
                      "best": best, "local": loc,
                      "gain_over_local_rs_qtl": round(best["net_rs_qtl"] - loc["net_rs_qtl"], 2) if best and loc else None,
                      "storage_loss_pct_per_day": cost_model.STORAGE_LOSS_PCT_PER_DAY.get(c, 0.0)})
    if len(items) < 2:
        return {"error": "Name at least two of Potato, Onion, Tomato, Wheat."}
    by_loss = sorted(items, key=lambda x: x["storage_loss_pct_per_day"], reverse=True)
    a, b = by_loss[0], by_loss[1]
    if a["storage_loss_pct_per_day"] >= PERISH_FACTOR * max(b["storage_loss_pct_per_day"], 1e-9):
        first, reason, other = a, "perishable", b
    else:
        with_gain = [x for x in items if x["gain_over_local_rs_qtl"] is not None]
        if with_gain:
            first = max(with_gain, key=lambda x: x["gain_over_local_rs_qtl"])
            other = next(x for x in items if x is not first)
            reason = "bigger_gain"
        else:
            first, reason, other = a, "perishable", b
    return {"origin_mandi": sell_advisor._norm(items[0]["crop"], None, origin_mandi)[2], "crops": items,
            "first": first["crop"], "reason": reason, "compared_with": other["crop"],
            "source": "Agmarknet prices + project cost model (storage loss per day = stated assumption)"}
