"""
cost_info.py
============
Answers "Delhi tak bhada kitna?", "mandi fees kitni?", "loading da kharcha?", "tamatar kitna kharab hoga?"
and "kaunsi gaadi lagegi?" from our cost model only (2026-12-03):

  freight  Rs FREIGHT_PER_QTL_KM per quintal per km x config.py DISTANCES_KM
  fee      MANDI_FEE_PCT of the sale price
  loading  LOADING_COST_PER_QTL per quintal
  spoilage crop_costs.py (ICAR-CIPHET 2015 transport + wholesaler-stage loss)
  vehicle  not in our data (said honestly); freight for the quantity is given instead

No new numbers: every value is a config.py / crop_costs.py constant or a product of them.
"""

try:
    from config import DISTANCES_KM, FREIGHT_PER_QTL_KM, LOADING_COST_PER_QTL, MANDI_FEE_PCT
except ImportError:  # pragma: no cover
    DISTANCES_KM, FREIGHT_PER_QTL_KM, LOADING_COST_PER_QTL, MANDI_FEE_PCT = {}, 0.22, 15.0, 0.02

SELL_MANDIS = ("Delhi", "Chandigarh", "Jaipur")


def _km(origin, target):
    """Same road km as the sale answers and the dashboard tables (cost_model.km_between)."""
    if origin not in DISTANCES_KM or target not in DISTANCES_KM:
        return None
    try:
        import cost_model
        return cost_model.km_between(origin, target)
    except Exception:  # pragma: no cover
        return DISTANCES_KM[origin][target]


def tool_get_cost_info(kind: str = "route", crop: str = None, origin_mandi: str = "Amritsar",
                       target_mandi: str = None, quantity_qtl: float = None) -> dict:
    """Cost-model facts for one question. kind: freight | fee | loading | spoilage | vehicle | route."""
    origin = (origin_mandi or "Amritsar").strip().title()
    target = (target_mandi or "").strip().title() or None
    crop = (crop or "").strip().title() or None
    try:
        qty = float(quantity_qtl) if quantity_qtl else None
    except (TypeError, ValueError):
        qty = None
    if origin not in DISTANCES_KM:
        return {"error": f"Mandi '{origin}' is not supported."}
    out = {"kind": kind, "origin_mandi": origin, "target_mandi": target, "crop": crop, "quantity_qtl": qty,
           "freight_rs_per_qtl_km": FREIGHT_PER_QTL_KM, "mandi_fee_pct": round(MANDI_FEE_PCT * 100, 2),
           "loading_rs_per_qtl": LOADING_COST_PER_QTL,
           "source": "AgriArbitrage cost model (config.py); spoilage: ICAR-CIPHET 2015 (crop_costs.py)",
           "vehicle_data": False}
    targets = [target] if target and target != origin else [m for m in SELL_MANDIS if m != origin]
    routes = []
    for m in targets:
        km = _km(origin, m)
        if km is None:
            continue
        per = round(km * FREIGHT_PER_QTL_KM, 2)
        r = {"mandi": m, "distance_km": km, "freight_rs_per_qtl": per}
        if qty:
            r["freight_total_rs"] = round(per * qty, 2)
        routes.append(r)
    out["routes"] = routes
    if crop:
        try:
            import crop_costs
            pct = crop_costs.spoilage_pct(crop, 1)
            out["spoilage_pct"] = round(pct * 100, 2) if pct is not None else None
        except Exception:  # pragma: no cover
            out["spoilage_pct"] = None
    if qty:
        out["loading_total_rs"] = round(LOADING_COST_PER_QTL * qty, 2)
    return out
