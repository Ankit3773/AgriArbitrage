"""
cost_model.py
=============
One trip's selling costs for the chat (2026-12-03), built on the project's cost model:

  freight   config.FREIGHT_PER_QTL_KM (Rs 0.22 per quintal per km) x the BILLED load x km.
            Vehicle tier by quantity: the farmer hires whole vehicles, so the billed load is the
            capacity of the cheapest set of vehicles that carries the quantity (a 12 qtl load goes in
            two 10 qtl vehicles = 20 qtl billed). Capacities are approximate (ASSUMPTIONS below).
  fee       config.MANDI_FEE_PCT (2 %) of the sale price
  loading   config.LOADING_COST_PER_QTL (Rs 15 per quintal)
  transit   crop_costs.spoilage_pct (ICAR-CIPHET 2015 transport + wholesaler-stage loss), only if km > 0
  holding   config.CROPS[crop]["store_per_day"] per quintal per day of waiting
  storage   STORAGE_LOSS_PCT_PER_DAY per day of waiting (assumption, see below)

tool_transport_quote(quantity_qtl, from_mandi, to_mandi) answers "gaadi kitne ki padegi?".
No LLM, no network. Every number is a constant here / in config.py / crop_costs.py or a product of them.
"""

from __future__ import annotations

from itertools import product

try:
    from config import CROPS, DISTANCES_KM, FREIGHT_PER_QTL_KM, HOLDING_COST_PER_QTL_DAY, LOADING_COST_PER_QTL, MANDI_FEE_PCT
except ImportError:  # pragma: no cover
    CROPS, DISTANCES_KM = {}, {}
    FREIGHT_PER_QTL_KM, HOLDING_COST_PER_QTL_DAY, LOADING_COST_PER_QTL, MANDI_FEE_PCT = 0.22, 2.0, 15.0, 0.02

# Vehicle tiers (key, capacity in quintals). Approximate payloads of common Indian goods vehicles.
VEHICLES = [
    ("mini", 10),      # Tata Ace / chhota hathi, ~1 tonne
    ("tempo", 25),     # Tata 407 / Eicher tempo, ~2.5 tonnes
    ("truck", 90),     # 6-wheel truck, ~9 tonnes
    ("big_truck", 160),  # 10-wheel truck, ~16 tonnes
]
MAX_VEHICLES = 12

# Storage / holding loss while the farmer waits, % of quantity per day. No sourced per-day figure was
# found (crop_costs.py covers transport and market stages only), so these are stated assumptions.
STORAGE_LOSS_PCT_PER_DAY = {"Tomato": 1.0, "Onion": 0.2, "Potato": 0.1, "Wheat": 0.02}

ASSUMPTIONS = [
    "Freight Rs %.2f per quintal per km (project cost model, config.py), paid on the whole vehicle." % FREIGHT_PER_QTL_KM,
    "Vehicle capacity approx.: mini truck 10 qtl, tempo 25 qtl, truck 90 qtl, big truck 160 qtl.",
    "Mandi fee %g%% of the sale price, loading Rs %g per quintal." % (MANDI_FEE_PCT * 100, LOADING_COST_PER_QTL),
    "Transit loss: ICAR-CIPHET 2015 transport + wholesaler stage (only when the crop travels).",
    "Distances: road km from config.py; for markets outside it, an estimate from the map.",
]
WAIT_ASSUMPTIONS = [
    "Holding cost per quintal per day from config.py (Potato 2.5, Onion 3.5, Tomato 7, Wheat 1.5).",
    "Storage loss per day (assumption, no sourced figure): Tomato 1%, Onion 0.2%, Potato 0.1%, Wheat 0.02%.",
]


def vehicle_plan(qty: float) -> dict:
    """Cheapest set of vehicles that carries qty: least billed quintals, then fewest vehicles."""
    qty = float(qty)
    if qty <= 0:
        return {"vehicles": [], "billed_qtl": 0.0, "trips": 0}
    caps = [c for _, c in VEHICLES]
    best = None
    limit = [min(MAX_VEHICLES, int(qty // c) + 1) for c in caps]
    for counts in product(*(range(n + 1) for n in limit)):
        cap = sum(n * c for n, c in zip(counts, caps))
        if cap < qty:
            continue
        key = (cap, sum(counts))
        if best is None or key < best[0]:
            best = (key, counts)
    if best is None:  # more than MAX_VEHICLES big trucks: fill big trucks
        n = int(-(-qty // caps[-1]))
        counts = (0, 0, 0, n)
        best = ((n * caps[-1], n), counts)
    (billed, trips), counts = best
    vehicles = [{"vehicle": k, "capacity_qtl": c, "count": n} for (k, c), n in zip(VEHICLES, counts) if n]
    return {"vehicles": vehicles, "billed_qtl": float(billed), "trips": trips}


def km_between(a: str, b: str) -> int | None:
    """Road km between two mandis: config.get_distance_km (OSRM cache, then the static table), so chat answers
    use the same km as the dashboard tables (results/ CSVs come from the same function)."""
    if a == b:
        return 0
    import nearest_mandi
    if a in DISTANCES_KM and b in DISTANCES_KM:
        try:
            return nearest_mandi._config_km(a, b)
        except Exception:  # pragma: no cover
            return int(DISTANCES_KM[a][b])
    return nearest_mandi._config_km(a, b)


def tool_get_distance(from_mandi: str = "Amritsar", to_mandi: str = "Delhi") -> dict:
    """Road distance (km) between two supported mandis and the freight per quintal at the model rate."""
    from chat_scope import canonical_mandi
    a = canonical_mandi(from_mandi) or None
    b = canonical_mandi(to_mandi) or None
    if not a or not b:
        return {"error": f"Use our mandis. Got from='{from_mandi}', to='{to_mandi}'."}
    km = km_between(a, b)
    if km is None:
        return {"error": f"No distance for {a} to {b}."}
    return {"from_mandi": a, "to_mandi": b, "distance_km": int(km),
            "freight_rs_per_qtl": round(km * FREIGHT_PER_QTL_KM, 2), "freight_rate_rs_per_qtl_km": FREIGHT_PER_QTL_KM,
            "source": "Road distance: OSRM route cache, else config.py table; freight: AgriArbitrage cost model"}


def trip_costs(crop: str, price: float, qty: float, km: float, wait_days: int = 0) -> dict:
    """Per-quintal and total costs of selling qty at price after a km trip and wait_days of waiting."""
    import crop_costs
    price, qty, km = float(price), float(qty), float(km or 0)
    plan = vehicle_plan(qty) if km > 0 else {"vehicles": [], "billed_qtl": 0.0, "trips": 0}
    freight_total = round(plan["billed_qtl"] * FREIGHT_PER_QTL_KM * km, 2)
    freight = round(freight_total / qty, 2) if qty else 0.0
    fee = round(price * MANDI_FEE_PCT, 2)
    loading = float(LOADING_COST_PER_QTL)
    transit = round(price * (crop_costs.spoilage_pct(crop, km) or 0.0), 2)
    store_day = float((CROPS.get(crop) or {}).get("store_per_day", HOLDING_COST_PER_QTL_DAY))
    holding = round(store_day * wait_days, 2)
    storage_loss = round(price * STORAGE_LOSS_PCT_PER_DAY.get(crop, 0.0) / 100 * wait_days, 2)
    total_cost = round(freight + fee + loading + transit + holding + storage_loss, 2)
    net = round(price - total_cost, 2)
    return {"price_rs_qtl": round(price, 2), "freight_rs_qtl": freight, "freight_total_rs": freight_total,
            "fee_rs_qtl": fee, "loading_rs_qtl": loading, "transit_loss_rs_qtl": transit,
            "holding_rs_qtl": holding, "storage_loss_rs_qtl": storage_loss, "cost_rs_qtl": total_cost,
            "net_rs_qtl": net, "net_total_rs": round(net * qty, 2), "quantity_qtl": qty, "distance_km": km,
            "wait_days": wait_days, "vehicle_plan": plan}


def tool_transport_quote(quantity_qtl: float = 10, from_mandi: str = "Amritsar", to_mandi: str = "Delhi") -> dict:
    """Vehicle tier, approximate freight, per-quintal cost and the assumptions for one trip."""
    from chat_scope import canonical_mandi
    try:
        qty = float(10 if quantity_qtl is None else quantity_qtl)
    except (TypeError, ValueError):
        return {"error": "quantity_qtl must be a number of quintals."}
    if qty <= 0:
        return {"error": "quantity_qtl must be more than 0."}
    a = canonical_mandi(from_mandi) or None
    b = canonical_mandi(to_mandi) or None
    if not a or not b:
        return {"error": f"Use our mandis. Got from='{from_mandi}', to='{to_mandi}'."}
    km = km_between(a, b)
    if km is None:
        return {"error": f"No distance for {a} to {b}."}
    plan = vehicle_plan(qty)
    freight_total = round(plan["billed_qtl"] * FREIGHT_PER_QTL_KM * km, 2)
    return {"from_mandi": a, "to_mandi": b, "distance_km": km, "quantity_qtl": qty, "vehicle_plan": plan,
            "freight_total_rs": freight_total, "freight_rs_qtl": round(freight_total / qty, 2),
            "loading_total_rs": round(LOADING_COST_PER_QTL * qty, 2),
            "freight_rate_rs_per_qtl_km": FREIGHT_PER_QTL_KM, "assumptions": ASSUMPTIONS,
            "source": "AgriArbitrage cost model (config.py) + vehicle capacities (approximate)"}
