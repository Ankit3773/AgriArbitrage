"""
price_trend.py
==============
"Is the onion price going up or down?" / "last week vs today" / "this time last year" (2026-12-03).

tool_get_price_trend(crop, mandi) reads the real Agmarknet history, read-only:
  1. data/processed/real_history.csv (one price per crop, mandi and day: the mandi's markets combined),
  2. else data/processed/real_history_markets.csv (median of the district's markets per day).
It returns the latest recorded price and the change against about 7 and 30 days before it, plus the
same week last year (median of the days around today minus 365). Every number is a recorded price with
its date; the only arithmetic is the difference, the percent and the median.
"""

import csv
import logging
import statistics
from datetime import datetime, timedelta

import nearest_mandi as nm

STEADY_PCT = 3.0       # within +-3 % counts as "about the same"
LOOKBACK = {"week": (7, 3), "month": (30, 5), "year": (365, 10)}   # days back, +- tolerance
SAME_WEEK_DAYS = 3     # same week last year = today-365 +-3 days (widened to +-7 if empty)
SERIES_DAYS = 45       # daily points for the trend card
ARROWS = {"up": "↑", "down": "↓", "steady": "→"}

_rh = {"key": None, "data": None}


def _history_path():
    import mandi_overview
    return mandi_overview.REAL_HISTORY_PATH


def _real_history() -> dict:
    """{(crop, mandi): {date: price}} from real_history.csv, or {} if it is missing."""
    path = _history_path()
    try:
        st = path.stat()
    except OSError:
        return {}
    key = (str(path), st.st_mtime, st.st_size)
    if _rh["key"] == key:
        return _rh["data"]
    data = {}
    try:
        with open(path, encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                if (r.get("data_source") or "real").strip() != "real":
                    continue
                try:
                    d = datetime.strptime(r["date"][:10], "%Y-%m-%d").date()
                    p = float(r["price"])
                except (KeyError, ValueError, TypeError):
                    continue
                if p > 0:
                    data.setdefault((r.get("crop", "").strip(), r.get("mandi", "").strip()), {})[d] = round(p, 2)
    except OSError as e:
        logging.warning(f"[price_trend] real_history.csv unreadable: {e}")
        return {}
    _rh.update(key=key, data=data)
    return data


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


def _change(now: float, old: float) -> dict:
    diff = round(now - old, 2)
    pct = round(diff / old * 100, 1) if old else 0.0
    direction = "up" if pct > STEADY_PCT else "down" if pct < -STEADY_PCT else "steady"
    return {"change_rs_qtl": diff, "change_pct": pct, "direction": direction, "arrow": ARROWS[direction]}


def tool_get_price_trend(crop: str, mandi: str = None) -> dict:
    crop = (crop or "").strip().title()
    mandi = (mandi or nm.DEFAULT_BUY_MANDI).strip().title()
    if crop not in nm.CROPS:
        return {"error": f"Price trends exist only for {list(nm.CROPS)}; '{crop}' has no history."}
    if mandi not in nm.ALL_MANDIS:
        return {"error": f"Mandi '{mandi}' is not supported. Supported: {list(nm.ALL_MANDIS)}"}
    daily = _real_history().get((crop, mandi)) or {}
    source = "Agmarknet history (data.gov.in), data/processed/real_history.csv: the mandi's daily price"
    markets = []
    if not daily:
        rows = (nm._history() or {}).get((crop, mandi)) or []
        daily = _daily(rows)
        source = ("Agmarknet history (data.gov.in), data/processed/real_history_markets.csv: "
                  "median of the district's markets per day")
        if daily:
            last = max(daily)
            markets = sorted({r["market"] for r in rows if r["date"] == last})
    if not daily:
        return {"crop": crop, "mandi": mandi, "available": False,
                "message": f"No price history for {crop} at {mandi}.", "source": source}
    last = max(daily)
    today = nm._today()
    out = {"crop": crop, "mandi": mandi, "available": True,
           "latest": {"date": last.isoformat(), "price_rs_qtl": daily[last]},
           "days_since_latest": (today - last).days, "markets": markets, "source": source,
           "as_of": today.isoformat()}
    for key, (days, tol) in LOOKBACK.items():
        d = _near(daily, last - timedelta(days=days), tol)
        if d is not None:
            out[key] = {"date": d.isoformat(), "price_rs_qtl": daily[d], **_change(daily[last], daily[d])}
    # "this time last year" is about today's date, not the last trading day
    d = _near(daily, today - timedelta(days=365), 10)
    if d is not None:
        out["same_day_last_year"] = {"date": d.isoformat(), "price_rs_qtl": daily[d]}
    centre = today - timedelta(days=365)
    for half in (SAME_WEEK_DAYS, 7):
        days = sorted(x for x in daily if abs((x - centre).days) <= half)
        if days:
            med = round(statistics.median(daily[x] for x in days), 2)
            out["same_week_last_year"] = {"from": days[0].isoformat(), "to": days[-1].isoformat(),
                                          "days": len(days), "price_rs_qtl": med, **_change(daily[last], med)}
            break
    main = out.get("week") or out.get("month")
    out["direction"] = main["direction"] if main else None
    out["arrow"] = main["arrow"] if main else None
    start = last - timedelta(days=SERIES_DAYS)
    out["series"] = [{"date": x.isoformat(), "price_rs_qtl": daily[x]} for x in sorted(daily) if x >= start]
    return out
