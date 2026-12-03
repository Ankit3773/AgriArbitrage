"""
live_sell.py
============
REAL "sell today" recommendation for the chat layer.

tool_get_live_sell_options(crop, origin_mandi="Amritsar", quantity_qtl=10):

  1. Today's real Agmarknet prices for the crop at every config.py mandi
     (live_prices.get_live_mandi_prices).
  2. Live rows can be district sub-markets (e.g. "Sahnewal APMC" under Ludhiana).
     Per mandi, the market with the highest modal price is that mandi's best
     option; the min-max range across all its markets is kept too.
  3. Net per quintal = live modal price - transport - mandi fee - loading,
     itemised by profit_calculator.calculate_net_profit (imported, not edited)
     with buy_price=0 and days_held=0. Shrinkage is NOT charged: the crop is
     sold today, so there is no holding or storage loss.
  4. Mandis are ranked by that net, best first. Total = net x quantity_qtl.
  5. Sanity check: where the model also has a predicted price for the same
     mandi, gap % = (predicted - live) / live x 100. A gap above 30 % is
     flagged, so the reply can say the model (demo data) differs from today's
     market. The gap is never hidden.

If no mandi has a live price today (or the API is down), the result says so
honestly and carries the model's predicted recommendation (demo data) as the
suggested fallback. It never invents a price.

Run `python3 live_sell.py` for the live-vs-predicted table of all 4 crops.
"""

import logging

try:
    from config import (ALL_MANDIS, BUY_MANDIS, CROPS, DEFAULT_BUY_MANDI, FREIGHT_PER_QTL_KM,
                        LOADING_COST_PER_QTL, MANDI_FEE_PCT, get_distance_km)
except ImportError:  # pragma: no cover - keep the chat alive without config.py
    CROPS = {"Potato": {}, "Onion": {}, "Tomato": {}, "Wheat": {}}
    BUY_MANDIS = {"Amritsar": {}, "Jalandhar": {}, "Ludhiana": {}, "Phagwara": {}}
    ALL_MANDIS = {**BUY_MANDIS, "Delhi": {}, "Chandigarh": {}, "Jaipur": {}}
    DEFAULT_BUY_MANDI = "Amritsar"
    FREIGHT_PER_QTL_KM, MANDI_FEE_PCT, LOADING_COST_PER_QTL = 0.22, 0.02, 15.0
    get_distance_km = None

try:
    from crop_costs import calculate_net_profit
except Exception:  # pragma: no cover - profit_calculator needs pandas/matplotlib
    calculate_net_profit = None

GAP_WARN_PCT = 30.0
TOP_N = 3
DEFAULT_QTY = 10.0
MAX_QTY = 100000.0


def _distance(origin: str, mandi: str) -> int:
    """Road km from config.get_distance_km (cached OSRM route or the static table, no live routing call)."""
    if origin == mandi:
        return 0
    if get_distance_km is not None:
        try:
            return int(get_distance_km(origin, mandi, use_osrm=False))
        except Exception as e:  # pragma: no cover
            logging.warning(f"[live_sell] distance lookup failed: {e}")
    return 0


def sell_today_costs(crop: str, origin: str, mandi: str, price: float, distance_km: float) -> dict:
    """
    Per-quintal costs of selling `price` at `mandi` today, from profit_calculator's itemisation
    (buy_price=0, days_held=0). Net = price - freight - mandi fee - loading - spoilage (crop_costs: transit +
    market handling loss, only when the crop is moved to another mandi). No holding: sold today.
    """
    if calculate_net_profit is not None:
        r = calculate_net_profit(crop=crop, buy_mandi=origin, sell_mandi=mandi, buy_price=0.0,
                                 sell_price=float(price), distance_km=float(distance_km), days_held=0)
        freight, fee, loading = r["freight_cost"], r["mandi_fee"], r["loading_unloading_cost"]
        spoil = r["shrinkage_loss"] if "spoilage_pct" in r else 0.0
    else:  # same formula with config.py constants
        freight = round(float(distance_km) * FREIGHT_PER_QTL_KM, 2)
        fee = round(float(price) * MANDI_FEE_PCT, 2)
        loading = round(LOADING_COST_PER_QTL, 2)
        try:
            from crop_costs import spoilage_cost
            spoil = spoilage_cost(crop, price, distance_km)
        except Exception:  # pragma: no cover
            spoil = 0.0
    net = round(float(price) - freight - fee - loading - spoil, 2)
    return {"transport_cost": freight, "mandi_fee": fee, "loading_cost": loading, "spoilage_cost": spoil,
            "total_cost": round(freight + fee + loading + spoil, 2), "net_per_qtl": net}


def _predicted_price(crop: str, mandi: str):
    """Model's forecast price (Rs/qtl) for this crop/mandi, or None (results CSVs may be missing)."""
    try:
        from chat_engine import tool_get_price_forecast
        r = tool_get_price_forecast(crop, mandi)
        if "error" not in r and r.get("forecast_price_rs_qtl") is not None:
            return float(r["forecast_price_rs_qtl"])
    except Exception as e:  # pragma: no cover
        logging.warning(f"[live_sell] forecast lookup failed: {e}")
    return None


def _data_source() -> str:
    try:
        from chat_scope import get_data_source
        return get_data_source()
    except Exception:  # pragma: no cover
        return "unknown"


def _predicted_recommendation(crop: str, origin: str) -> dict | None:
    """The model's best sell mandi (get_recommendations), labelled as a prediction."""
    try:
        from chat_engine import tool_get_recommendations
        rec = tool_get_recommendations(crop, origin)
    except Exception as e:  # pragma: no cover
        logging.warning(f"[live_sell] recommendation lookup failed: {e}")
        return None
    if not isinstance(rec, dict) or "error" in rec or not rec.get("options"):
        return None
    best = rec["options"][0]
    src = _data_source()
    return {
        "label": "Prediction (model, demo data)" if src == "synthetic" else "Prediction (model)",
        "data_source": src,
        "sell_at": best["sell_at"],
        "forecast_price_rs_qtl": best["forecast_price_rs_qtl"],
        "days_ahead": best["days_held"],
        "net_profit_per_qtl": best["net_profit_per_qtl"],
        "buy_price_rs_qtl": best["buy_price_rs_qtl"],
        "distance_km": best["distance_km"],
        # Every trip loses money after costs (gain over selling at the origin is negative):
        # the model's advice is to sell locally, not at sell_at.
        "sell_local": float(best["net_profit_per_qtl"]) < 0,
    }


def gap_pct(live: float, predicted: float) -> float:
    """(predicted - live) / live x 100, rounded to 1 decimal."""
    return round((float(predicted) - float(live)) / float(live) * 100.0, 1)


def _mandi_option(crop: str, origin: str, mandi: str, rows: list, qty: float) -> dict:
    best = max(rows, key=lambda r: r["modal_price_rs_qtl"])
    price = float(best["modal_price_rs_qtl"])
    dist = _distance(origin, mandi)
    costs = sell_today_costs(crop, origin, mandi, price, dist)
    district = best.get("district") or mandi
    opt = {
        "mandi": mandi,
        "market": best["market"],
        "district": district,
        "main_market": bool(best.get("main_market")),
        "display_name": f"{best['market']} ({district} district)",
        "variety": best.get("variety", ""),
        "live_price_rs_qtl": price,
        "range_min_rs_qtl": float(min(r["min_price_rs_qtl"] for r in rows)),
        "range_max_rs_qtl": float(max(r["max_price_rs_qtl"] for r in rows)),
        "markets_count": len(rows),
        "markets": [r["market"] for r in rows],
        "distance_km": dist,
        "days_held": 0,
        **costs,
        "total_net_rs": round(costs["net_per_qtl"] * qty, 2),
        "arrival_date": best.get("arrival_date"),
    }
    pred = _predicted_price(crop, mandi)
    if pred is not None:
        g = gap_pct(price, pred)
        opt["predicted_price_rs_qtl"] = pred
        opt["gap_pct"] = g
        opt["big_gap"] = abs(g) > GAP_WARN_PCT
    return opt


def tool_get_live_sell_options(crop: str, origin_mandi: str = "Amritsar", quantity_qtl: float = 10) -> dict:
    """
    Where to sell TODAY at real Agmarknet prices, ranked by net per quintal after
    transport, mandi fee and loading. See the module docstring for the method.
    """
    crop = (crop or "").strip().title()
    origin = (origin_mandi or DEFAULT_BUY_MANDI).strip().title()
    if crop not in CROPS:
        return {"error": f"Crop '{crop}' is not supported. Supported: {list(CROPS)}"}
    if origin not in BUY_MANDIS:
        return {"error": f"Origin mandi '{origin}' is not supported. Supported: {list(BUY_MANDIS)}"}
    try:
        qty = float(quantity_qtl if quantity_qtl not in (None, "") else DEFAULT_QTY)
    except (TypeError, ValueError):
        qty = DEFAULT_QTY
    if not 0 < qty <= MAX_QTY:
        qty = DEFAULT_QTY

    try:
        import live_prices  # attribute lookup at call time, so tests can stub it
        live = live_prices.get_live_mandi_prices(crop)
    except Exception as e:
        logging.error(f"[live_sell] live price lookup failed: {e}")
        live = {"available": False, "api_ok": False, "prices": [], "mandis_without_data": list(ALL_MANDIS),
                "message": f"The live price service is not reachable right now ({type(e).__name__})."}
    if live.get("error"):
        return {"error": live["error"]}

    out = {
        "crop": crop,
        "origin_mandi": origin,
        "quantity_qtl": qty,
        "source": "Agmarknet (data.gov.in)",
        "method": "net per quintal = today's modal price - transport (km x freight) - mandi fee - loading "
                  "- crop spoilage in transit (ICAR-CIPHET 2015, only if moved); no holding (sold today)",
        "api_ok": bool(live.get("api_ok")),
        "failed_states": live.get("failed_states") or [],
    }
    prediction = _predicted_recommendation(crop, origin)
    if prediction:
        out["prediction"] = prediction

    groups: dict = {}
    for r in live.get("prices") or []:
        if r.get("mandi") in ALL_MANDIS:
            groups.setdefault(r["mandi"], []).append(r)

    failed = set(out["failed_states"])
    try:
        unreached = [m for m in (live.get("mandis_without_data") or [])
                     if m not in groups and failed & set(live_prices.states_for_mandi(m))]
    except Exception:
        unreached = []
    out["mandis_not_reached"] = unreached  # Agmarknet did not answer for these: price unknown, not "none"

    if not live.get("available") or not groups:
        out.update({
            "live_available": False,
            "arrival_date": None,
            "mandis_without_data": [m for m in (live.get("mandis_without_data") or list(ALL_MANDIS))
                                    if m not in unreached],
            "options": [], "top3": [], "best": None,
            "message": (live.get("message") or f"No live price for {crop} today.")
                       + " Use the model's predicted recommendation" + (" (demo data)" if _data_source() == "synthetic" else "") + " instead.",
            "suggestion": "get_recommendations",
        })
        return out

    options = [_mandi_option(crop, origin, m, rows, qty) for m, rows in groups.items()]
    options.sort(key=lambda o: o["net_per_qtl"], reverse=True)
    for i, o in enumerate(options, 1):
        o["rank"] = i
    arrival = live.get("arrival_date") or options[0].get("arrival_date")
    big = [{"mandi": o["mandi"], "display_name": o["display_name"], "live_price_rs_qtl": o["live_price_rs_qtl"],
            "predicted_price_rs_qtl": o["predicted_price_rs_qtl"], "gap_pct": o["gap_pct"]}
           for o in options if o.get("big_gap")]
    out.update({
        "live_available": True,
        "arrival_date": arrival,
        "label": f"Based on today's real Agmarknet prices ({arrival})",
        "best": options[0],
        "top3": options[:TOP_N],
        "options": options,
        "total_for_quantity_rs": options[0]["total_net_rs"],
        "mandis_without_data": [m for m in (live.get("mandis_without_data") or [])
                                if m not in groups and m not in unreached],
        "big_gap_mandis": big,
        "message": f"Today's real Agmarknet prices for {crop} in {len(options)} mandi(s).",
    })
    if big:
        trained = "trained on demo data" if _data_source() == "synthetic" else "a forecast"
        out["gap_note"] = (f"The model forecast is {trained} and differs from today's real "
                           f"market by more than {GAP_WARN_PCT:g}% here. Lead with the live price.")
    return out


# ── Live vs predicted table (python3 live_sell.py) ───────────────────────────
def live_vs_predicted_rows(crops=None, retries: int = 2) -> list:
    """One row per (crop, mandi) with a live price today: best market, live modal, predicted, gap %."""
    import live_prices
    rows = []
    for crop in crops or list(CROPS):
        live = live_prices.get_live_mandi_prices(crop)
        for _ in range(retries):  # Agmarknet often times out: ask again for the states that failed
            if not live.get("failed_states"):
                break
            with live_prices._lock:
                for st in live["failed_states"]:
                    live_prices._cache.pop((crop, st), None)
            live = live_prices.get_live_mandi_prices(crop)
        groups: dict = {}
        for r in live.get("prices") or []:
            groups.setdefault(r["mandi"], []).append(r)
        if live.get("failed_states"):
            rows.append({"crop": crop, "mandi": "-", "market": "Agmarknet did not respond for: "
                         + ", ".join(live["failed_states"]), "live": None, "predicted": None, "gap_pct": None})
        if not groups:
            rows.append({"crop": crop, "mandi": "-", "market": live.get("message", "no live price today"),
                         "live": None, "predicted": None, "gap_pct": None})
            continue
        for mandi in [m for m in ALL_MANDIS if m in groups]:
            best = max(groups[mandi], key=lambda r: r["modal_price_rs_qtl"])
            pred = _predicted_price(crop, mandi)
            rows.append({"crop": crop, "mandi": mandi,
                         "market": f"{best['market']} ({best['district']} district)",
                         "date": best["arrival_date"],
                         "live": best["modal_price_rs_qtl"], "predicted": pred,
                         "gap_pct": gap_pct(best["modal_price_rs_qtl"], pred) if pred else None})
    return rows


def _print_table(rows: list) -> None:
    def money(v):
        return "-" if v is None else f"{v:,.0f}"

    print(f"{'Crop':<7} {'Mandi':<11} {'Best live market today':<44} {'Live':>7} {'Pred':>7} {'Gap %':>7}")
    print("-" * 88)
    for r in rows:
        if r["mandi"] == "-":
            print(f"{r['crop']:<7} {'-':<11} {r['market']}")
            continue
        gap = "-" if r["gap_pct"] is None else f"{r['gap_pct']:+.1f}" + (" !" if abs(r["gap_pct"]) > GAP_WARN_PCT else "")
        print(f"{r['crop']:<7} {r['mandi']:<11} {r['market'][:44]:<44} {money(r['live']):>7} "
              f"{money(r['predicted']):>7} {gap:>7}")
    print(f"\nLive = today's Agmarknet modal price (Rs/qtl), best market of the mandi. Pred = model forecast "
          f"(Rs/qtl). Gap = (pred - live) / live; '!' = more than {GAP_WARN_PCT:g}%.")


if __name__ == "__main__":
    import sys
    _print_table(live_vs_predicted_rows(sys.argv[1:] or None))
