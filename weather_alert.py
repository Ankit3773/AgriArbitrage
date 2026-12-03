"""
weather_alert.py
================
Rain in the next 3 days at the farmer's mandi, for one warning line in sell / wait answers about
perishables (tomato, onion) (2026-12-03).

Open-Meteo forecast API (free, no key): daily precipitation_sum and precipitation_probability_max at the
mandi's coordinates from config.ALL_MANDIS. Cached in memory for 1 hour; 4 s timeout; any failure means
"no alert" (the answer never waits on or breaks over the weather). weather.py (teammate file) is not used
because it writes its cache into data/, which the chat layer must not touch.
"""

from __future__ import annotations

import logging
import time

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
PERISHABLE = ("Tomato", "Onion")
RAIN_MM = 5.0          # 3-day total at or above this ...
RAIN_PROB = 60         # ... or any day with this chance or more = alert
DAYS = 3
TIMEOUT_S = 4
_cache: dict = {}


def rain_outlook(mandi: str) -> dict | None:
    """{mandi, days: [{date, rain_mm, prob_pct}], rain_mm_total, max_prob_pct, rain_expected, source} or None."""
    try:
        from config import ALL_MANDIS
        loc = ALL_MANDIS.get(mandi) or {}
        lat, lon = loc["lat"], loc["lon"]
    except Exception:
        return None
    hit = _cache.get(mandi)
    if hit and time.time() - hit[0] < 3600:
        return hit[1]
    try:
        import requests
        r = requests.get(FORECAST_URL, timeout=TIMEOUT_S, params={
            "latitude": lat, "longitude": lon, "daily": "precipitation_sum,precipitation_probability_max",
            "forecast_days": DAYS, "timezone": "Asia/Kolkata"})
        r.raise_for_status()
        d = r.json()["daily"]
        days = [{"date": t, "rain_mm": float(mm or 0), "prob_pct": int(p or 0)}
                for t, mm, p in zip(d["time"], d["precipitation_sum"], d["precipitation_probability_max"])]
    except Exception as e:
        logging.info(f"[weather_alert] no forecast for {mandi}: {e}")
        return None
    total = round(sum(x["rain_mm"] for x in days), 1)
    prob = max((x["prob_pct"] for x in days), default=0)
    out = {"mandi": mandi, "days": days, "rain_mm_total": total, "max_prob_pct": prob,
           "rain_expected": total >= RAIN_MM or prob >= RAIN_PROB, "source": "Open-Meteo forecast (open-meteo.com)"}
    _cache[mandi] = (time.time(), out)
    return out


def alert_for(crop: str, mandi: str) -> dict | None:
    """The outlook if rain is expected and the crop is perishable, else None."""
    if crop not in PERISHABLE:
        return None
    o = rain_outlook(mandi)
    return o if o and o.get("rain_expected") else None
