"""
sell_advisor.py
===============
ONE clear selling recommendation with the money amount (2026-12-03): "kahan bechun / kitna milega /
rukun ya bechun / aadha abhi aadha baad mein".

  tool_get_best_sale(crop, quantity_qtl, origin_mandi)
      Every option with a recent price: markets in the farmer's own district (local) and our other
      mandis (nearby), each costed with cost_model.trip_costs (vehicle tier by quantity, freight, 2 % fee,
      loading, transit loss). The best is the most money in hand; the local option is always returned.
  tool_get_sell_or_wait(crop, quantity_qtl, origin_mandi, days)
      Today's best vs waiting `days`: the model's forecast price (a model estimate, saved for 3 days
      ahead) minus holding, storage loss and the same trip costs. "Wait" only when the gain is larger
      than the model's typical error (MAPE from the real-data metrics) on that price. Without a forecast
      for that many days: the break-even price rise is given and the advice is to sell.
  tool_get_split_sale(crop, quantity_qtl, origin_mandi, days=3)
      All now vs half now + half in `days` vs all later, with the same rules.

Prices: market_tools.tool_get_price (live Agmarknet today, else the last reported price; older than
FRESH_DAYS is not used). Forecasts: chat_engine.tool_get_price_forecast (results/, read-only).
Every number in the output is a price from those tools, a cost-model constant or arithmetic on them.
"""

from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor

import cost_model

FRESH_DAYS = 14
DEFAULT_QTY = 10.0
FORECAST_DAYS = 3          # the pipeline saves a 3-day forecast per mandi
MANDIS = ("Amritsar", "Jalandhar", "Ludhiana", "Phagwara", "Delhi", "Chandigarh", "Jaipur")


# ── Prices ───────────────────────────────────────────────────────────────────
def _price_rows(crop: str, origin: str) -> list:
    """[{mandi, market, kind (local|nearby), price, date, source, days_old, km}] for every price on record."""
    import market_tools
    import nearest_mandi as nm

    def one(m):
        try:
            return m, market_tools.tool_get_price(crop, m)
        except Exception as e:  # one mandi failing never breaks the answer
            logging.warning(f"[sell_advisor] price {crop}@{m} failed: {e}")
            return m, {}
    with ThreadPoolExecutor(max_workers=len(MANDIS)) as pool:
        got = dict(pool.map(one, MANDIS))
    rows = []
    for m in MANDIS:
        res = got.get(m) or {}
        prices = res.get("prices") or []
        if m == origin:
            for p in prices:  # every market of the farmer's own district
                coords = nm.district_coords(res.get("district") or m, p["market"])
                km = nm.road_km(origin, coords) if coords else 0
                rows.append({"mandi": m, "market": p["market"], "kind": "local", "price": p["price_rs_qtl"],
                             "date": p["date"], "source": p["source"], "days_old": p.get("days_old"),
                             "km": int(km or 0)})
        elif prices:
            p = prices[0]
            rows.append({"mandi": m, "market": p["market"], "kind": "nearby", "price": p["price_rs_qtl"],
                         "date": p["date"], "source": p["source"], "days_old": p.get("days_old"),
                         "km": cost_model.km_between(origin, m)})
    return rows


def _fresh(row) -> bool:
    return row.get("source") == "live" or (row.get("days_old") is not None and row["days_old"] <= FRESH_DAYS)


def _option(crop, row, qty, wait_days=0, price=None):
    c = cost_model.trip_costs(crop, price if price is not None else row["price"], qty, row["km"] or 0, wait_days)
    return {"mandi": row["mandi"], "market": row["market"], "kind": row["kind"], "distance_km": row["km"] or 0,
            "date": row["date"], "source": row["source"], **c}


def _norm(crop, qty, origin):
    from chat_scope import SUPPORTED_BUY_MANDIS, canonical_crop, canonical_mandi
    c = canonical_crop(crop)
    o = canonical_mandi(origin or "Amritsar", list(SUPPORTED_BUY_MANDIS)) if origin else "Amritsar"
    try:
        q = float(qty) if qty else None
    except (TypeError, ValueError):
        q = None
    return c, (q if q and q > 0 else None), o


# ── 1. Best sale today ───────────────────────────────────────────────────────
def tool_get_best_sale(crop: str, quantity_qtl: float = None, origin_mandi: str = "Amritsar", _rows=None) -> dict:
    c, q, origin = _norm(crop, quantity_qtl, origin_mandi)
    if not c:
        return {"error": f"Crop '{crop}' is not supported. Use Potato, Onion, Tomato or Wheat."}
    if not origin:
        return {"error": f"Mandi '{origin_mandi}' is not one of our Punjab mandis."}
    qty = q or DEFAULT_QTY
    rows = _rows if _rows is not None else _price_rows(c, origin)
    usable = [r for r in rows if r.get("price") and _fresh(r)]
    options = sorted((_option(c, r, qty) for r in usable), key=lambda o: o["net_total_rs"], reverse=True)
    local_opts = [o for o in options if o["kind"] == "local"]
    local = max(local_opts, key=lambda o: o["net_total_rs"]) if local_opts else None
    stale_local = None
    if not local:
        old = [r for r in rows if r["kind"] == "local" and r.get("price")]
        if old:
            r0 = max(old, key=lambda r: r["date"])
            stale_local = {"market": r0["market"], "price_rs_qtl": r0["price"], "date": r0["date"]}
    best = options[0] if options else None
    out = {"crop": c, "origin_mandi": origin, "quantity_qtl": qty, "quantity_given": q is not None,
           "best": best, "local": local, "local_last_reported": stale_local, "options": options[:6],
           "gain_over_local_rs": (round(best["net_total_rs"] - local["net_total_rs"], 2) if best and local else None),
           "no_recent_price": [r["mandi"] for r in rows if r.get("price") and not _fresh(r)],
           "assumptions": cost_model.ASSUMPTIONS,
           "source": "Agmarknet prices (live today, else last reported within %d days) + project cost model" % FRESH_DAYS}
    if c == "Wheat":
        import nearest_mandi as nm
        out["msp"] = {"msp_rs_qtl": nm.WHEAT_MSP_RS_QTL, "season": nm.WHEAT_MSP_SEASON, "source": nm.WHEAT_MSP_SOURCE}
    return out


# ── Model error (MAPE) ───────────────────────────────────────────────────────
def model_error(horizon: int = FORECAST_DAYS) -> dict | None:
    """MAPE of the pipeline's best model at this horizon (results/, read-only), else overall."""
    from chat_engine import RESULTS_DIR, _read_csv
    best = None
    try:
        txt = (RESULTS_DIR / "progress_summary.txt").read_text(encoding="utf-8")
        m = re.search(r"Best model\s*:\s*(\w+)\s*\((\w+)\)", txt)
        best = (m.group(1), m.group(2)) if m else None
    except OSError:
        pass

    def pick(rows):
        rows = [r for r in rows if r.get("model") and r.get("model") != "Naive" and r.get("MAPE")]
        if best:
            hit = [r for r in rows if (r["model"], r.get("stage")) == best]
            if hit:
                return hit[0]
        return min(rows, key=lambda r: float(r["RMSE"]), default=None)
    rows = [r for r in _read_csv("table_model_comparison_by_horizon.csv") if str(r.get("horizon")) == str(horizon)]
    row, src = pick(rows), "table_model_comparison_by_horizon.csv"
    if row is None:
        row, src = pick(_read_csv("table_model_comparison.csv")), "table_model_comparison.csv"
    if row is None:
        return None
    return {"mape_pct": round(float(row["MAPE"]), 2), "model": f"{row['model']} ({row.get('stage', '')})",
            "horizon_days": horizon if "horizon" in src else None, "source": f"results/{src}"}


def _forecast(crop: str, mandi: str) -> dict | None:
    try:
        from chat_engine import tool_get_price_forecast
        fc = tool_get_price_forecast(crop, mandi)
    except Exception:
        return None
    if not isinstance(fc, dict) or "error" in fc or not fc.get("forecast_price_rs_qtl"):
        return None
    return fc


def _wait_best(crop, rows, qty, days):
    """Best option after waiting `days` (forecast price at each mandi with a recent price), or None."""
    import nearest_mandi
    excluded = nearest_mandi._excluded()   # too little real data: no forecast is used there (real_pipeline.py)
    best = None
    seen = set()
    for r in rows:
        if r["mandi"] in seen or not _fresh(r) or (crop, r["mandi"]) in excluded:
            continue
        seen.add(r["mandi"])
        fc = _forecast(crop, r["mandi"])
        if not fc or int(fc.get("days_ahead") or FORECAST_DAYS) != days:
            continue
        o = _option(crop, r, qty, wait_days=days, price=float(fc["forecast_price_rs_qtl"]))
        o.update(forecast_days=days, today_price_rs_qtl=r["price"], estimate=True)
        if best is None or o["net_total_rs"] > best["net_total_rs"]:
            best = o
    return best


def _data_label():
    try:
        from chat_scope import get_data_source
        return get_data_source()
    except Exception:  # pragma: no cover
        return "unknown"


def _weather(crop, origin):
    try:
        import weather_alert
        return weather_alert.alert_for(crop, origin)
    except Exception:  # pragma: no cover
        return None


# ── 2. Sell or wait ──────────────────────────────────────────────────────────
def tool_get_sell_or_wait(crop: str, quantity_qtl: float = None, origin_mandi: str = "Amritsar", days: int = 3,
                          _rows=None) -> dict:
    c, q, origin = _norm(crop, quantity_qtl, origin_mandi)
    if not c or not origin:
        return {"error": "Use Potato, Onion, Tomato or Wheat and one of our Punjab mandis."}
    try:
        days = max(1, min(30, int(days or FORECAST_DAYS)))
    except (TypeError, ValueError):
        days = FORECAST_DAYS
    qty = q or DEFAULT_QTY
    rows = _rows if _rows is not None else _price_rows(c, origin)
    today = tool_get_best_sale(c, qty, origin, _rows=rows)
    now = today.get("best")
    out = {"crop": c, "origin_mandi": origin, "quantity_qtl": qty, "quantity_given": q is not None, "days": days,
           "today": now, "local": today.get("local"), "local_last_reported": today.get("local_last_reported"),
           "wait": None, "model_error": None,
           "data_source": _data_label(), "weather": _weather(c, origin),
           "wait_assumptions": cost_model.WAIT_ASSUMPTIONS, "assumptions": cost_model.ASSUMPTIONS}
    if not now:
        out.update(decision="no_price", reason="no recent price for this crop in our mandis")
        return out
    wait = _wait_best(c, rows, qty, days)
    if wait is None:
        hold = cost_model.trip_costs(c, now["price_rs_qtl"], qty, now["distance_km"], days)
        rise = round(hold["holding_rs_qtl"] + hold["storage_loss_rs_qtl"], 2)
        out.update(decision="sell_now", reason="no_forecast", forecast_days_available=FORECAST_DAYS,
                   break_even_rise_rs_qtl=rise, wait_cost_rs_qtl=rise, wait_cost_total_rs=round(rise * qty, 2))
        return out
    err = model_error(days)
    risk = round((err["mape_pct"] / 100 if err else 0.15) * wait["price_rs_qtl"] * qty, 2)
    gain = round(wait["net_total_rs"] - now["net_total_rs"], 2)
    out.update(wait=wait, model_error=err, gain_rs=gain, risk_rs=risk,
               price_range_rs_qtl=([round(wait["price_rs_qtl"] * (1 - err["mape_pct"] / 100), 2),
                                    round(wait["price_rs_qtl"] * (1 + err["mape_pct"] / 100), 2)] if err else None))
    if gain > risk and not (out["weather"] and gain < 2 * risk):
        out.update(decision="wait", reason="gain_beats_error")
    elif gain > 0:
        out.update(decision="sell_now", reason="gain_within_error")
    else:
        out.update(decision="sell_now", reason="wait_loses")
    return out


# ── 3. Split sale ────────────────────────────────────────────────────────────
def tool_get_split_sale(crop: str, quantity_qtl: float = None, origin_mandi: str = "Amritsar", days: int = 3,
                        _rows=None) -> dict:
    c, q, origin = _norm(crop, quantity_qtl, origin_mandi)
    if not c or not origin:
        return {"error": "Use Potato, Onion, Tomato or Wheat and one of our Punjab mandis."}
    qty = q or DEFAULT_QTY
    rows = _rows if _rows is not None else _price_rows(c, origin)
    full = tool_get_sell_or_wait(c, qty, origin, days, _rows=rows)
    out = {"crop": c, "origin_mandi": origin, "quantity_qtl": qty, "quantity_given": q is not None, "days": days,
           "local": full.get("local"), "local_last_reported": full.get("local_last_reported"),
           "data_source": full.get("data_source"), "weather": full.get("weather"), "model_error": full.get("model_error"),
           "assumptions": cost_model.ASSUMPTIONS, "wait_assumptions": cost_model.WAIT_ASSUMPTIONS}
    now = full.get("today")
    if not now:
        out.update(decision="no_price")
        return out
    plans = {"all_now": {"now": now, "later": None, "total_rs": now["net_total_rs"], "risk_rs": 0.0}}
    if full.get("wait"):
        half = qty / 2
        h_now = tool_get_best_sale(c, half, origin, _rows=rows)["best"]
        h_later = _wait_best(c, rows, half, days)
        err = full.get("model_error")
        e = err["mape_pct"] / 100 if err else 0.15
        plans["all_later"] = {"now": None, "later": full["wait"], "total_rs": full["wait"]["net_total_rs"],
                              "risk_rs": round(e * full["wait"]["price_rs_qtl"] * qty, 2)}
        if h_now and h_later:
            plans["half_half"] = {"now": h_now, "later": h_later,
                                  "total_rs": round(h_now["net_total_rs"] + h_later["net_total_rs"], 2),
                                  "risk_rs": round(e * h_later["price_rs_qtl"] * half, 2)}
    base = plans["all_now"]["total_rs"]
    for p in plans.values():
        p["gain_vs_all_now_rs"] = round(p["total_rs"] - base, 2)
    # pick the plan whose gain over selling everything now beats its own risk by the most
    pick = max(plans, key=lambda k: (plans[k]["gain_vs_all_now_rs"] - plans[k]["risk_rs"]) if k != "all_now" else 0.0)
    if pick != "all_now" and plans[pick]["gain_vs_all_now_rs"] - plans[pick]["risk_rs"] <= 0:
        pick = "all_now"
    out.update(plans=plans, decision=pick, forecast_available=bool(full.get("wait")))
    return out


# ── Message helpers ──────────────────────────────────────────────────────────
_DAY_WORDS = [
    (15, ["15 din", "15 day", "pandrah", "do hafte", "2 hafte", "two weeks", "2 weeks", "15 दिन", "पंद्रह", "दो हफ्ते",
          "दो हफ़्ते", "15 ਦਿਨ", "ਪੰਦਰਾਂ", "ਦੋ ਹਫ਼ਤੇ"]),
    (7, ["7 din", "7 day", "saat din", "ek hafta", "hafte", "hafta", "week", "7 दिन", "सात दिन", "हफ्ते", "हफ़्ते",
         "हफ्ता", "7 ਦਿਨ", "ਸੱਤ ਦਿਨ", "ਹਫ਼ਤੇ", "ਹਫ਼ਤਾ", "ਹਫਤੇ"]),
    (3, ["3 din", "3 day", "teen din", "3 दिन", "तीन दिन", "3 ਦਿਨ", "ਤਿੰਨ ਦਿਨ"]),
]
HALF_WORDS = ["aadha", "adha", "half", "aadhi", "आधा", "आधी", "ਅੱਧਾ", "ਅੱਧੀ", "split", "thoda abhi", "थोड़ा अभी"]


def wait_days(message: str) -> int | None:
    low = str(message or "").lower()
    m = re.search(r"(\d{1,2})\s*(din|day|days|दिन|ਦਿਨ)", low)
    if m:
        return int(m.group(1))
    for n, words in _DAY_WORDS:
        if any(w in low for w in words):
            return n
    return None


def asks_split(message: str) -> bool:
    low = str(message or "").lower()
    return any(w in low for w in HALF_WORDS)
