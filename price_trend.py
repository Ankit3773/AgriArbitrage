"""
price_trend.py
==============
"Is the onion price going up or down?" / "last week vs today" / "this time last year" (2026-12-03).

tool_get_price_trend(crop, mandi) reads the real per-market Agmarknet history that nearest_mandi.py
already loads (data/processed/real_history_markets.csv, read-only) and returns the median price of the
mandi's district markets on the latest day, about 7 and 30 days before it, and about a year before it.
Every number is a recorded price with its date; the only arithmetic is the difference and the percent.
"""

import statistics
from datetime import timedelta

import nearest_mandi as nm

STEADY_PCT = 3.0       # within +-3 % counts as "about the same"
LOOKBACK = {"week": (7, 3), "month": (30, 5), "year": (365, 10)}   # days back, +- tolerance


def _daily(rows) -> dict:
    by_day = {}
    for r in rows:
        by_day.setdefault(r["date"], []).append(r["price"])
    return {d: round(statistics.median(p), 2) for d, p in by_day.items()}


def _near(daily: dict, target, tol: int):
    best = None
    for d in daily:
        gap = abs((d - target).days)
        if gap <= tol and (best is None or gap < abs((best - target).days)):
            best = d
    return best


def tool_get_price_trend(crop: str, mandi: str = None) -> dict:
    crop = (crop or "").strip().title()
    mandi = (mandi or nm.DEFAULT_BUY_MANDI).strip().title()
    if crop not in nm.CROPS:
        return {"error": f"Crop '{crop}' is not supported. Supported: {list(nm.CROPS)}"}
    if mandi not in nm.ALL_MANDIS:
        return {"error": f"Mandi '{mandi}' is not supported. Supported: {list(nm.ALL_MANDIS)}"}
    hist = nm._history()
    rows = (hist or {}).get((crop, mandi)) or []
    if not rows:
        return {"crop": crop, "mandi": mandi, "available": False,
                "message": f"No price history for {crop} at {mandi}."}
    daily = _daily(rows)
    last = max(daily)
    out = {"crop": crop, "mandi": mandi, "available": True, "latest": {"date": last.isoformat(), "price_rs_qtl": daily[last]},
           "days_since_latest": (nm._today() - last).days,
           "markets": sorted({r["market"] for r in rows if r["date"] == last}),
           "source": "Agmarknet history (data.gov.in), median of the district's markets per day"}
    for key, (days, tol) in LOOKBACK.items():
        d = _near(daily, last - timedelta(days=days), tol)
        if d is None:
            continue
        old = daily[d]
        diff = round(daily[last] - old, 2)
        pct = round(diff / old * 100, 1) if old else 0.0
        out[key] = {"date": d.isoformat(), "price_rs_qtl": old, "change_rs_qtl": diff, "change_pct": pct,
                    "direction": "up" if pct > STEADY_PCT else "down" if pct < -STEADY_PCT else "steady"}
    # "this time last year" is about today's date, not the last trading day
    d = _near(daily, nm._today() - timedelta(days=365), 10)
    if d is not None:
        out["same_day_last_year"] = {"date": d.isoformat(), "price_rs_qtl": daily[d]}
    return out
