"""
truck_share.py
==============
Farmers sharing one vehicle (2026-12-07): "padosi ke saath truck share", "ਅਸੀਂ 3 ਕਿਸਾਨ ਮਿਲ ਕੇ 60 ਕੁਇੰਟਲ".

  asks_share(message)      -> True for a share / together / N-farmers question
  parse_shares(message)    -> {"shares": [qtl per farmer], "farmers": n, "split": "given" | "equal" | "two"}
  tool_share_truck(shares, origin_mandi, crop=None, to_mandi=None)
      the vehicle tier for the combined load, each farmer's freight alone vs his share of the shared
      vehicle (by quintals) and the saving in rupees. Freight = cost_model (Rs 0.22 per quintal of vehicle
      space per km): sharing saves only the part-empty space each farmer would otherwise pay for.

No LLM, no network beyond what sell_advisor already reads for the destination.
"""

from __future__ import annotations

import re

STRONG = ["share", "sharing", "milke", "mil ke", "milkar", "mil kar", "sanjha", "sanjhi", "saanjha", "together",
          "jointly", "pool", "मिलकर", "मिल के", "मिलके", "साझा", "साझी", "ਮਿਲ ਕੇ", "ਮਿਲਕੇ", "ਰਲ ਕੇ", "ਰਲਕੇ",
          "ਸਾਂਝ", "ਸਾਂਝੀ", "ਸਾਂਝਾ"]
SOFT = ["saath", "sath", "ikatthe", "ikathe", "with my neighbour", "साथ", "इकट्ठे", "इकट्ठा", "ਨਾਲ", "ਇਕੱਠੇ", "ਇਕੱਠਾ"]
CONTEXT = ["truck", "tempo", "gaadi", "gadi", "vehicle", "bhada", "bhaada", "kiraya", "freight", "padosi", "padosiyon",
           "neighbour", "neighbor", "kisan", "farmers", "ट्रक", "टेम्पो", "गाड़ी", "भाड़ा", "किराया", "पड़ोसी", "किसान",
           "ਟਰੱਕ", "ਟੈਂਪੂ", "ਗੱਡੀ", "ਭਾੜਾ", "ਕਿਰਾਇਆ", "ਗੁਆਂਢੀ", "ਕਿਸਾਨ"]
FARMER_WORDS = ["kisan", "kisaan", "farmers", "farmer", "log", "किसान", "ਕਿਸਾਨ", "ਜਣੇ"]
MAX_FARMERS = 10


def _low(message: str) -> str:
    import intent_router as ir
    return ir.spoken_numbers(ir.normalize_text(message or ""))


def asks_share(message: str) -> bool:
    import intent_router as ir
    low = _low(message)
    if ir._any(low, STRONG):
        return True
    return ir._any(low, SOFT) and ir._any(low, CONTEXT) and (ir._any(low, ["truck", "tempo", "gaadi", "gadi",
                                                                            "vehicle", "ट्रक", "गाड़ी", "ਟਰੱਕ", "ਗੱਡੀ",
                                                                            "ਟੈਂਪੂ"]) or farmers_in(message))


def farmers_in(message: str):
    """'3 kisan' / 'teen kisan' / 'ਅਸੀਂ 3 ਕਿਸਾਨ' -> 3, else None."""
    import intent_router as ir
    low = ir.normalize_text(message or "")
    words = "|".join(re.escape(w) for w in sorted(ir.NUMBER_WORDS, key=len, reverse=True) if ir.NUMBER_WORDS[w] < 20)
    m = re.search(r"(?<![\w.])(\d{1,2}|" + words + r")\s*(?:" + "|".join(re.escape(w) for w in FARMER_WORDS) + r")", low)
    if not m:
        return None
    n = int(m.group(1)) if m.group(1).isdigit() else ir.NUMBER_WORDS.get(m.group(1))
    return int(n) if n and 2 <= n <= MAX_FARMERS and n == int(n) else None


def parse_shares(message: str) -> dict:
    import intent_router as ir
    low = _low(message)
    qtys = []
    for m in ir._QTY_RE.finditer(low):
        q = ir._to_qtl(float(m.group(1)), m.group(2))
        if q:
            qtys.append(q)
    n = farmers_in(message)
    if len(qtys) >= 2:
        return {"shares": qtys[:MAX_FARMERS], "farmers": len(qtys[:MAX_FARMERS]), "split": "given"}
    if len(qtys) == 1:
        k = n or 2
        each = round(qtys[0] / k, 2)
        return {"shares": [each] * k, "farmers": k, "split": "equal" if n else "two"}
    return {"shares": [], "farmers": n, "split": None}


def tool_share_truck(shares: list, origin_mandi: str = "Amritsar", crop: str | None = None,
                     to_mandi: str | None = None) -> dict:
    """Freight per farmer alone vs in one shared vehicle, and the saving."""
    import cost_model
    import sell_advisor
    from chat_scope import canonical_crop, canonical_mandi
    try:
        shares = [float(s) for s in shares or [] if float(s) > 0][:MAX_FARMERS]
    except (TypeError, ValueError):
        return {"error": "shares must be quintals per farmer."}
    if len(shares) < 2:
        return {"error": "Need the quintals of at least 2 farmers."}
    origin = canonical_mandi(origin_mandi) or "Amritsar"
    c = canonical_crop(crop) if crop else None
    total = round(sum(shares), 2)
    dest, km, best = None, None, None
    if to_mandi and canonical_mandi(to_mandi):
        dest = {"mandi": canonical_mandi(to_mandi), "kind": "target"}
        km = cost_model.km_between(origin, dest["mandi"])
    elif c:
        sale = sell_advisor.tool_get_best_sale(c, total, origin)
        best = sale.get("best") if isinstance(sale, dict) and "error" not in sale else None
        if best:
            dest, km = {k: best.get(k) for k in ("mandi", "market", "kind", "price_rs_qtl", "net_rs_qtl", "date")}, \
                best.get("distance_km")
    if dest is None:
        dest = {"mandi": "Delhi", "kind": "default"}
        km = cost_model.km_between(origin, "Delhi")
    out = {"origin_mandi": origin, "crop": c, "total_qtl": total, "destination": dest, "distance_km": km,
           "rate_rs_per_qtl_km": cost_model.FREIGHT_PER_QTL_KM, "assumptions": cost_model.ASSUMPTIONS[:2],
           "source": "AgriArbitrage cost model (config.py) + vehicle capacities (approximate)"}
    if not km:
        out["local"] = True
        return out
    rate = cost_model.FREIGHT_PER_QTL_KM
    plan = cost_model.vehicle_plan(total)
    shared_total = round(plan["billed_qtl"] * rate * km, 2)
    farmers = []
    for s in shares:
        alone_plan = cost_model.vehicle_plan(s)
        alone = round(alone_plan["billed_qtl"] * rate * km, 2)
        part = round(shared_total * s / total, 2)
        farmers.append({"quantity_qtl": s, "alone_plan": alone_plan, "alone_rs": alone, "shared_rs": part,
                        "saving_rs": round(alone - part, 2)})
    out.update({"shared_plan": plan, "shared_total_rs": shared_total, "farmers": farmers,
                "alone_total_rs": round(sum(f["alone_rs"] for f in farmers), 2),
                "saving_total_rs": round(sum(f["saving_rs"] for f in farmers), 2)})
    return out
