"""
live_prices.py
==============
Today's REAL mandi prices from the data.gov.in Agmarknet "current daily price"
API (resource 9ef84268-d588-465a-a308-a864a43d0070), for the chat layer.

- Key: DATA_GOV_API_KEY from .env (never hardcoded, never returned).
- Scope: only config.py crops and mandis (CROPS, BUY_MANDIS, SELL_MANDIS).
- Agmarknet market/district names are mapped to config.py mandis with
  data_loader._match_canonical_mandi (imported, data_loader.py is not edited).
- One API call per (crop, state), all states fetched in parallel, 15 s timeout,
  results cached in memory for 30 minutes (failures for 60 s, so a dead API
  does not slow every chat turn).
- Exact duplicate rows are dropped, and so are other commodities that the
  Agmarknet filter lumps in (e.g. "Sweet Potato" variety under Potato).
- If the API fails or has no row for today, the result says so honestly
  ("available": False). It never invents a price.
"""

import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

try:
    from dotenv import load_dotenv
    load_dotenv(BASE_DIR / ".env", override=False)
except ImportError:
    pass

try:
    from config import ALL_MANDIS, CROPS
except ImportError:  # keep the chat alive even if config.py cannot be imported
    CROPS = {"Potato": {}, "Onion": {}, "Tomato": {}, "Wheat": {}}
    ALL_MANDIS = {
        "Amritsar": {"state": "Punjab"}, "Jalandhar": {"state": "Punjab"},
        "Ludhiana": {"state": "Punjab"}, "Phagwara": {"state": "Punjab"},
        "Delhi": {"state": "Delhi"}, "Chandigarh": {"state": "Punjab"},
        "Jaipur": {"state": "Rajasthan"},
    }

try:  # reuse the pipeline's URL, headers and market matching (read-only import)
    from data_loader import AGMARKNET_URL, HEADERS, MARKET_ALIASES, _match_canonical_mandi, _parse_date
except Exception:  # pragma: no cover - data_loader needs pandas; degrade gracefully
    AGMARKNET_URL = "https://api.data.gov.in/resource/9ef84268-d588-465a-a308-a864a43d0070"
    HEADERS = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
    MARKET_ALIASES = {}
    _match_canonical_mandi = None
    _parse_date = None

SOURCE_LABEL = "Agmarknet (data.gov.in)"
TIMEOUT_S = 15
CACHE_TTL_S = 30 * 60
FAIL_TTL_S = 60
PAGE_LIMIT = 2000          # one page per (crop, state); offset paging is unreliable
MIN_VALID_PRICE = 50.0     # Agmarknet has placeholder rows like 0.01 Rs/qtl

# Agmarknet uses these state names; Chandigarh APMC is its own UT there.
_EXTRA_STATES = {"Chandigarh": ["Chandigarh"], "Delhi": ["NCT of Delhi"]}

# Varieties that are really a different crop (Agmarknet files them under the commodity).
_OTHER_CROP_VARIETIES = {"Potato": ("sweet",)}

_cache: dict = {}
_lock = threading.Lock()


def api_key_configured() -> bool:
    return bool((os.environ.get("DATA_GOV_API_KEY") or "").strip())


def _states_for(mandis: list) -> list:
    states = []
    for m in mandis:
        for s in [ALL_MANDIS[m]["state"]] + _EXTRA_STATES.get(m, []):
            if s not in states:
                states.append(s)
    return states


def _to_float(v):
    try:
        return float(str(v).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def _fetch_state(crop: str, state: str) -> dict:
    """{'ok': bool, 'records': [...], 'error': str|None}; cached per (crop, state)."""
    key = (crop, state)
    now = time.time()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit["at"] < (CACHE_TTL_S if hit["ok"] else FAIL_TTL_S):
            return hit

    api_key = (os.environ.get("DATA_GOV_API_KEY") or "").strip()
    if not api_key:
        out = {"ok": False, "records": [], "error": "DATA_GOV_API_KEY is not set", "at": now}
    else:
        try:
            import requests
            resp = requests.get(
                AGMARKNET_URL,
                params={"api-key": api_key, "format": "json", "limit": PAGE_LIMIT,
                        "filters[commodity]": crop, "filters[state]": state},
                headers=HEADERS, timeout=TIMEOUT_S,
            )
            if resp.status_code != 200:
                out = {"ok": False, "records": [], "error": f"HTTP {resp.status_code}", "at": now}
            else:
                out = {"ok": True, "records": resp.json().get("records", []) or [], "error": None, "at": now}
        except Exception as e:
            out = {"ok": False, "records": [], "error": f"{type(e).__name__}", "at": now}
    if not out["ok"]:
        logging.warning(f"[live_prices] {crop}/{state} failed: {out['error']}")
        # Keep serving an earlier good answer from today rather than dropping the state.
        if hit and hit["ok"] and date.fromtimestamp(hit["at"]) == date.today():
            stale = {**hit, "at": now - CACHE_TTL_S + FAIL_TTL_S}  # retry the API again in FAIL_TTL_S
            with _lock:
                _cache[key] = stale
            return stale
    with _lock:
        _cache[key] = out
    return out


def states_for_mandi(mandi: str) -> list:
    """Agmarknet state names that are queried for one config.py mandi."""
    return _states_for([mandi]) if mandi in ALL_MANDIS else []


def _match(market: str, district: str, state: str):
    if _match_canonical_mandi is not None:
        return _match_canonical_mandi(market, district, state)
    text = f"{market} {district}".lower()
    return next((m for m in ALL_MANDIS if m.lower() in text), None)


def _is_main_market(mandi: str, market: str) -> bool:
    """True when the Agmarknet market itself is the mandi's town (not another market in its district)."""
    aliases = MARKET_ALIASES.get(mandi, [mandi])
    return any(a.lower() in market.lower() for a in aliases)


def _parse_day(s: str):
    if _parse_date is not None:
        ts = _parse_date(s)
        return ts.date() if ts is not None else None
    try:
        d, m, y = s.strip().split("/")
        return date(int(y), int(m), int(d))
    except Exception:
        return None


def get_live_mandi_prices(crop: str, mandi: str | None = None) -> dict:
    """
    Today's real Agmarknet prices (Rs/quintal) for a config.py crop at one
    config.py mandi, or at every config.py mandi when mandi is None.

    Returns
    -------
    {
      "crop", "mandi" (or None), "source": "Agmarknet (data.gov.in)", "today": "YYYY-MM-DD",
      "available": bool,                 # True only if at least one row is dated today
      "arrival_date": "DD/MM/YYYY" | None,
      "prices": [ {mandi, market, district, state, variety, min_price_rs_qtl,
                   max_price_rs_qtl, modal_price_rs_qtl, arrival_date, main_market} ],
      "mandis_without_data": [...],      # asked-for mandis with no row today
      "failed_states": [...],            # Agmarknet states whose request failed (timeout, HTTP error)
      "api_ok": bool, "message": str
    }
    """
    crop = (crop or "").strip().title()
    today = date.today()
    base = {"crop": crop, "mandi": mandi, "source": SOURCE_LABEL, "today": today.isoformat(),
            "available": False, "arrival_date": None, "prices": [], "mandis_without_data": [],
            "failed_states": []}

    if crop not in CROPS:
        return {**base, "api_ok": False, "error": f"Crop '{crop}' is not supported. Supported: {list(CROPS)}"}
    if mandi is not None:
        mandi = mandi.strip().title()
        if mandi not in ALL_MANDIS:
            return {**base, "api_ok": False,
                    "error": f"Mandi '{mandi}' is not supported. Supported: {list(ALL_MANDIS)}"}
        base["mandi"] = mandi
    targets = [mandi] if mandi else list(ALL_MANDIS)

    if not api_key_configured():
        return {**base, "api_ok": False, "mandis_without_data": targets,
                "message": "Live prices are not configured (DATA_GOV_API_KEY missing), so there is "
                           f"no live price for {crop} today."}

    rows, api_ok, errors, failed_states, seen = [], False, [], [], set()
    states = _states_for(targets)
    with ThreadPoolExecutor(max_workers=len(states)) as pool:
        fetched = list(pool.map(lambda s: (s, _fetch_state(crop, s)), states))
    for state, res in fetched:
        if not res["ok"]:
            errors.append(res["error"])
            failed_states.append(state)
            continue
        api_ok = True
        for r in res["records"]:
            dedupe_key = tuple(str(r.get(k, "")).strip() for k in
                               ("market", "district", "variety", "arrival_date", "min_price", "max_price", "modal_price"))
            if dedupe_key in seen:
                continue
            seen.add(dedupe_key)
            variety = str(r.get("variety", "")).lower()
            if any(w in variety for w in _OTHER_CROP_VARIETIES.get(crop, ())):
                continue
            market = str(r.get("market", "")).strip()
            district = str(r.get("district", "")).strip()
            st = str(r.get("state", state)).strip()
            canon = _match(market, district, st)
            if canon not in targets:
                continue
            modal = _to_float(r.get("modal_price"))
            if modal is None or modal < MIN_VALID_PRICE:
                continue
            day = _parse_day(str(r.get("arrival_date", "")))
            if day != today:
                continue
            p_min = _to_float(r.get("min_price"))
            p_max = _to_float(r.get("max_price"))
            rows.append({
                "mandi": canon,
                "market": market,
                "district": district,
                "state": st,
                "variety": str(r.get("variety", "")).strip(),
                "min_price_rs_qtl": p_min if p_min and p_min >= MIN_VALID_PRICE else modal,
                "max_price_rs_qtl": p_max if p_max and p_max >= MIN_VALID_PRICE else modal,
                "modal_price_rs_qtl": modal,
                "arrival_date": str(r.get("arrival_date", "")).strip(),
                "main_market": _is_main_market(canon, market),
            })

    base["failed_states"] = failed_states  # states whose request failed (their mandis count as "no price")
    if not api_ok:
        return {**base, "api_ok": False, "mandis_without_data": targets,
                "message": f"The Agmarknet live price service is not reachable right now ({errors[0] if errors else 'error'}), "
                           f"so there is no live price for {crop} today."}

    # Main town market first, then by market name, per mandi in config order.
    order = {m: i for i, m in enumerate(targets)}
    rows.sort(key=lambda x: (order[x["mandi"]], not x["main_market"], x["market"]))
    have = {x["mandi"] for x in rows}
    missing = [m for m in targets if m not in have]
    if not rows:
        where = mandi or "any supported mandi"
        return {**base, "api_ok": True, "mandis_without_data": missing,
                "message": f"No live price for {crop} in {where} today on Agmarknet."}
    return {**base, "api_ok": True, "available": True, "arrival_date": rows[0]["arrival_date"],
            "prices": rows, "mandis_without_data": missing,
            "message": f"Today's real prices for {crop} from Agmarknet."}


def get_live_region_rows(crop: str, states: list) -> dict:
    """
    Today's real Agmarknet rows for a config.py crop in EVERY market of the given states,
    not only the 7 config.py mandis (used by nearest_mandi.py to find the nearest market
    with a price today). Same cache, cleaning and "today only" rule as get_live_mandi_prices.

    {"rows": [{market, district, state, variety, min/max/modal_price_rs_qtl, arrival_date}],
     "failed_states": [...], "api_ok": bool}
    """
    crop = (crop or "").strip().title()
    if crop not in CROPS or not api_key_configured() or not states:
        return {"rows": [], "failed_states": [], "api_ok": False}
    today = date.today()
    with ThreadPoolExecutor(max_workers=len(states)) as pool:
        fetched = list(pool.map(lambda s: (s, _fetch_state(crop, s)), states))
    rows, failed, api_ok, seen = [], [], False, set()
    for state, res in fetched:
        if not res["ok"]:
            failed.append(state)
            continue
        api_ok = True
        for r in res["records"]:
            st = str(r.get("state", state)).strip()
            if st.lower() != state.lower():  # the API's state filter can leak other states
                continue
            key = tuple(str(r.get(k, "")).strip() for k in
                        ("market", "district", "variety", "arrival_date", "min_price", "max_price", "modal_price"))
            if key in seen:
                continue
            seen.add(key)
            if any(w in str(r.get("variety", "")).lower() for w in _OTHER_CROP_VARIETIES.get(crop, ())):
                continue
            modal = _to_float(r.get("modal_price"))
            if modal is None or modal < MIN_VALID_PRICE:
                continue
            if _parse_day(str(r.get("arrival_date", ""))) != today:
                continue
            p_min, p_max = _to_float(r.get("min_price")), _to_float(r.get("max_price"))
            rows.append({
                "market": str(r.get("market", "")).strip(),
                "district": str(r.get("district", "")).strip(),
                "state": st,
                "variety": str(r.get("variety", "")).strip(),
                "min_price_rs_qtl": p_min if p_min and p_min >= MIN_VALID_PRICE else modal,
                "max_price_rs_qtl": p_max if p_max and p_max >= MIN_VALID_PRICE else modal,
                "modal_price_rs_qtl": modal,
                "arrival_date": str(r.get("arrival_date", "")).strip(),
                "config_mandi": _match(str(r.get("market", "")), str(r.get("district", "")), st),
            })
    return {"rows": rows, "failed_states": failed, "api_ok": api_ok}


def _fetch_district(state: str, district: str) -> dict:
    """All commodities reported today in one district (no commodity filter); cached like _fetch_state."""
    key = ("*district*", state, district)
    now = time.time()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit["at"] < hit.get("ttl", CACHE_TTL_S if hit["ok"] else FAIL_TTL_S):
            return hit
    api_key = (os.environ.get("DATA_GOV_API_KEY") or "").strip()
    if not api_key:
        out = {"ok": False, "records": [], "error": "DATA_GOV_API_KEY is not set", "at": now}
    else:
        try:
            import requests
            resp = requests.get(
                AGMARKNET_URL,
                params={"api-key": api_key, "format": "json", "limit": PAGE_LIMIT,
                        "filters[state]": state, "filters[district]": district},
                headers=HEADERS, timeout=TIMEOUT_S,
            )
            if resp.status_code != 200:
                out = {"ok": False, "records": [], "error": f"HTTP {resp.status_code}", "at": now}
            else:
                out = {"ok": True, "records": resp.json().get("records", []) or [], "error": None, "at": now}
        except Exception as e:
            out = {"ok": False, "records": [], "error": f"{type(e).__name__}", "at": now}
    if not out["ok"] or not out["records"]:
        # Failed, or empty (data.gov.in empties the resource for a while when it reloads it):
        # keep today's last good answer, and ask again soon instead of caching "nothing" for 30 min.
        if not out["ok"]:
            logging.warning(f"[live_prices] district {district}/{state} failed: {out['error']}")
        if hit and hit["ok"] and hit["records"] and date.fromtimestamp(hit["at"]) == date.today():
            stale = {**hit, "at": now, "ttl": FAIL_TTL_S}
            with _lock:
                _cache[key] = stale
            return stale
        out["ttl"] = FAIL_TTL_S
    with _lock:
        _cache[key] = out
    return out


def get_live_district_rows(state: str, districts: list, max_age_days: int = 2) -> dict:
    """
    The latest real Agmarknet rows for EVERY commodity in the given district(s) of one state
    (one call per district, no commodity filter, cached 30 min). Used by mandi_overview.py.
    Rows older than max_age_days are dropped; each row keeps its own arrival_date.

    {"rows": [{commodity, market, district, state, variety, min/max/modal_price_rs_qtl, arrival_date}],
     "api_ok": bool, "failed": [district, ...], "arrival_date": "DD/MM/YYYY" | None}
    """
    if not api_key_configured() or not districts:
        return {"rows": [], "api_ok": False, "failed": list(districts or []), "arrival_date": None}
    today = date.today()
    with ThreadPoolExecutor(max_workers=len(districts)) as pool:
        fetched = list(pool.map(lambda d: (d, _fetch_district(state, d)), districts))
    rows, failed, api_ok, seen = [], [], False, set()
    for district, res in fetched:
        if not res["ok"]:
            failed.append(district)
            continue
        api_ok = True
        for r in res["records"]:
            if str(r.get("state", state)).strip().lower() != state.lower():
                continue
            key = tuple(str(r.get(k, "")).strip() for k in ("commodity", "market", "variety", "arrival_date",
                                                              "min_price", "max_price", "modal_price"))
            if key in seen:
                continue
            seen.add(key)
            commodity = str(r.get("commodity", "")).strip()
            if any(w in str(r.get("variety", "")).lower() for w in _OTHER_CROP_VARIETIES.get(commodity, ())):
                continue
            modal = _to_float(r.get("modal_price"))
            if modal is None or modal < MIN_VALID_PRICE:
                continue
            day = _parse_day(str(r.get("arrival_date", "")))
            if day is None or not 0 <= (today - day).days <= max_age_days:
                continue
            p_min, p_max = _to_float(r.get("min_price")), _to_float(r.get("max_price"))
            rows.append({
                "commodity": commodity,
                "market": str(r.get("market", "")).strip(),
                "district": str(r.get("district", "")).strip(),
                "state": str(r.get("state", state)).strip(),
                "variety": str(r.get("variety", "")).strip(),
                "min_price_rs_qtl": p_min if p_min and p_min >= MIN_VALID_PRICE else modal,
                "max_price_rs_qtl": p_max if p_max and p_max >= MIN_VALID_PRICE else modal,
                "modal_price_rs_qtl": modal,
                "arrival_date": str(r.get("arrival_date", "")).strip(),
            })
    latest = max((_parse_day(r["arrival_date"]) for r in rows), default=None)
    return {"rows": rows, "api_ok": api_ok, "failed": failed,
            "arrival_date": latest.strftime("%d/%m/%Y") if latest else None}


if __name__ == "__main__":  # quick manual check: python3 live_prices.py Onion Ludhiana
    import json
    import sys
    print(json.dumps(get_live_mandi_prices(sys.argv[1] if len(sys.argv) > 1 else "Onion",
                                           sys.argv[2] if len(sys.argv) > 2 else None),
                     indent=2, ensure_ascii=False))
