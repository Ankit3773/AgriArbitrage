"""
live_strip.py
=============
"Today's prices" strip for the AgriBot greeting: one real Agmarknet price per
config.py crop, from live_prices.get_live_mandi_prices (which caches per state).

Degrades gracefully: Agmarknet often times out per state, so each crop is looked
up in parallel inside a fixed time budget. A crop with no price today (or no answer
in time) is marked unavailable; if no crop has a price, "any" is False and the
browser simply shows no strip. Never invents a price.
"""

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait

from chat_scope import SUPPORTED_CROPS, fmt_inr, local_name
from lang_data import norm_lang, t

BUDGET_S = 20          # the greeting never waits longer than this for Agmarknet
CACHE_OK_S = 10 * 60   # a strip with prices is reused for 10 minutes
CACHE_FAIL_S = 60      # an empty strip is retried after a minute
CROP_ICONS = {"Potato": "🥔", "Onion": "🧅", "Tomato": "🍅", "Wheat": "🌾"}

_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="live-strip")
_lock = threading.Lock()
_cache = {"at": 0.0, "data": None}


def _lookup(crop: str) -> dict:
    from live_prices import get_live_mandi_prices
    live = get_live_mandi_prices(crop)
    rows = live.get("prices") or []
    if not live.get("available") or not rows:
        return {"crop": crop, "available": False}
    r = rows[0]  # config order (Amritsar first), main town market first: see live_prices
    return {"crop": crop, "available": True, "mandi": r["mandi"], "market": r["market"],
            "main_market": bool(r.get("main_market")), "modal_price_rs_qtl": r["modal_price_rs_qtl"],
            "arrival_date": r.get("arrival_date") or live.get("arrival_date") or ""}


def _fetch_all() -> list:
    futures = {c: _pool.submit(_lookup, c) for c in SUPPORTED_CROPS}
    wait(list(futures.values()), timeout=BUDGET_S)
    out = []
    for crop, fut in futures.items():
        try:
            out.append(fut.result(timeout=0) if fut.done() else {"crop": crop, "available": False,
                                                                 "timed_out": True})
        except Exception as e:
            logging.warning(f"[live_strip] {crop} failed: {e}")
            out.append({"crop": crop, "available": False})
    return out


def get_strip(lang: str = "en") -> dict:
    """{"any": bool, "items": [{crop, available, label, icon, price_inr, mandi_label, market, date, ask}]}"""
    lang = norm_lang(lang)
    with _lock:
        fresh = _cache["data"] is not None and (
            time.time() - _cache["at"] < (CACHE_OK_S if any(i["available"] for i in _cache["data"]) else CACHE_FAIL_S))
        data = _cache["data"] if fresh else None
    if data is None:
        try:
            data = _fetch_all()
        except Exception as e:  # the strip is decoration: never fail the page
            logging.warning(f"[live_strip] failed: {e}")
            data = [{"crop": c, "available": False} for c in SUPPORTED_CROPS]
        with _lock:
            _cache.update(at=time.time(), data=data)

    items = []
    for d in data:
        item = {"crop": d["crop"], "available": d["available"], "icon": CROP_ICONS.get(d["crop"], "🌱"),
                "label": local_name(d["crop"], lang),
                "ask": t(lang, "fu_today_crop", crop=local_name(d["crop"], lang))}
        if d["available"]:
            v = float(d["modal_price_rs_qtl"])
            item.update({"price_inr": fmt_inr(v, 0 if v == int(v) else 2), "mandi": d["mandi"],
                         "mandi_label": local_name(d["mandi"], lang), "market": d["market"],
                         "date": d["arrival_date"]})
        items.append(item)
    return {"any": any(i["available"] for i in items), "items": items,
            "source": "Agmarknet (data.gov.in)", "unit": t(lang, "u")}
