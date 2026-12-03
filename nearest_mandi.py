"""
nearest_mandi.py
================
The chat must never dead-end on "no data for Amritsar".

For a crop x origin mandi that was excluded by main_real.py (too little real Agmarknet data,
e.g. Wheat at Amritsar) or has no price in the last FRESH_DAYS days, and whenever the farmer
asks for the "nearest / nearby / aas paas / najdeek / ਨੇੜੇ" mandi, the bot walks this chain and
shows EVERY level that has data, each with its date and source:

  1. Same-district markets: data/processed/real_history_markets.csv (Agmarknet history per
     market). Last reported modal price and date per market in the origin's district; older than
     FRESH_DAYS days is labelled "last reported".
  2. Today's live Agmarknet price in any market of the origin's state (live_prices.py), placed by
     district headquarters coordinates (approximate road km, shown with "~").
  3. Nearest config.py mandis WITH recent data, ranked by config.get_distance_km. Price = today's
     live price at that mandi, else its latest price within FRESH_DAYS days. Net per quintal and
     total for the farmer's quantity with the chat's cost model (live_sell.sell_today_costs:
     freight Rs/qtl/km from config.py, 2% mandi fee, loading, crop_costs.py transit loss).
     The best net is recommended.
  4. Wheat only: MSP reference from msp_official.json (msp_data.py) with a note that Punjab mandis buy wheat
     mostly at MSP during procurement (April-June). config.py still has the old 2,275 (not edited).
  5. Truly nothing: say so once, list what has data, and offer a tap chip for the nearest option.

A "no data" sentence already said earlier in the conversation is never repeated.
`tool_get_nearby_options` is the LLM tool (get_nearby_options); `answer` is the offline reply;
chat_cards builds the "nearby" card from the tool JSON. Every number comes from the tool result.
"""

import csv
import logging
import math
import re
from datetime import date, datetime, timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
MARKETS_PATH = BASE_DIR / "data" / "processed" / "real_history_markets.csv"   # read-only

try:
    from config import ALL_MANDIS, BUY_MANDIS, CROPS, DEFAULT_BUY_MANDI, get_distance_km
except ImportError:  # pragma: no cover - keep the chat alive without config.py
    ALL_MANDIS = {
        "Amritsar": {"state": "Punjab", "lat": 31.6340, "lon": 74.8723},
        "Jalandhar": {"state": "Punjab", "lat": 31.3260, "lon": 75.5762},
        "Ludhiana": {"state": "Punjab", "lat": 30.9010, "lon": 75.8573},
        "Phagwara": {"state": "Punjab", "lat": 31.2240, "lon": 75.7708},
        "Delhi": {"state": "Delhi", "lat": 28.7041, "lon": 77.1025},
        "Chandigarh": {"state": "Punjab", "lat": 30.7333, "lon": 76.7794},
        "Jaipur": {"state": "Rajasthan", "lat": 26.9124, "lon": 75.7873},
    }
    BUY_MANDIS = {m: ALL_MANDIS[m] for m in ("Amritsar", "Jalandhar", "Ludhiana", "Phagwara")}
    CROPS = {"Potato": {}, "Onion": {}, "Tomato": {}, "Wheat": {}}
    DEFAULT_BUY_MANDI = "Amritsar"
    get_distance_km = None

FRESH_DAYS = 14         # a price older than this is "last reported", not current
MAX_DISTRICT_MARKETS = 6
MAX_LIVE_MARKETS = 5
ROAD_FACTOR = 1.25      # road km ~ 1.25 x straight-line km (live markets placed by district HQ)

# Wheat MSP and procurement months: one sourced copy in msp_official.json (msp_data.py), 2026-12-03.
# config.py still has 2,275 from an older season; the chat does not use it.
import msp_data as _msp  # noqa: E402

_WHEAT = _msp.msp_for("Wheat") or {}
WHEAT_MSP_RS_QTL = _WHEAT.get("msp_rs_qtl")
WHEAT_MSP_SEASON = _WHEAT.get("season") or ""
WHEAT_MSP_SOURCE = _WHEAT.get("source_short") or _WHEAT.get("source") or ""
_PROC = _msp.procurement("Wheat") or {}
WHEAT_PROCUREMENT_MONTHS = (_PROC.get("start_month") or 4, _PROC.get("bulk_end_month") or 6)

# Agmarknet uses these state names for a config.py mandi's state.
_STATE_ALIASES = {"Delhi": ["NCT of Delhi"], "Chandigarh": ["Chandigarh"]}

# District headquarters (lat, lon). Keys are lower-case letters only; aliases cover Agmarknet spellings.
DISTRICT_COORDS = {
    # Punjab
    "amritsar": (31.634, 74.872), "tarntaran": (31.451, 74.927), "gurdaspur": (32.041, 75.405),
    "pathankot": (32.274, 75.652), "hoshiarpur": (31.532, 75.917), "kapurthala": (31.380, 75.384),
    "jalandhar": (31.326, 75.576), "nawanshahr": (31.125, 76.116), "ludhiana": (30.901, 75.857),
    "moga": (30.817, 75.170), "ferozpur": (30.925, 74.613), "fazilka": (30.403, 74.028),
    "faridkot": (30.676, 74.756), "muktsar": (30.474, 74.516), "bathinda": (30.211, 74.945),
    "mansa": (29.998, 75.393), "barnala": (30.374, 75.546), "sangrur": (30.245, 75.844),
    "malerkotla": (30.531, 75.879), "patiala": (30.340, 76.386), "fatehgarh": (30.645, 76.385),
    "rupnagar": (30.966, 76.533), "mohali": (30.704, 76.717),
    # Chandigarh, Delhi
    "chandigarh": (30.733, 76.779), "delhi": (28.704, 77.102),
    # Haryana
    "panchkula": (30.694, 76.861), "ambala": (30.378, 76.776), "yamunanagar": (30.129, 77.268),
    "kurukshetra": (29.969, 76.878), "kaithal": (29.801, 76.400), "karnal": (29.686, 76.990),
    "panipat": (29.391, 76.963), "sonipat": (28.993, 77.016), "jind": (29.316, 76.316),
    "fatehabad": (29.515, 75.455), "sirsa": (29.534, 75.029), "hisar": (29.149, 75.722),
    "bhiwani": (28.793, 76.139), "charkhidadri": (28.592, 76.271), "rohtak": (28.895, 76.607),
    "jhajjar": (28.607, 76.657), "mahendragarh": (28.044, 76.105), "rewari": (28.198, 76.619),
    "gurgaon": (28.459, 77.027), "nuh": (28.103, 77.001), "faridabad": (28.408, 77.318),
    "palwal": (28.144, 77.326),
    # Himachal Pradesh
    "una": (31.468, 76.270), "kangra": (32.219, 76.323), "hamirpur": (31.686, 76.522),
    "bilaspur": (31.339, 76.760), "mandi": (31.708, 76.932), "solan": (30.905, 77.097),
    "shimla": (31.105, 77.173), "sirmaur": (30.560, 77.296), "chamba": (32.556, 76.126),
    "kullu": (31.958, 77.109),
    # Jammu (closest J&K districts to Punjab)
    "jammu": (32.726, 74.857), "kathua": (32.370, 75.523), "samba": (32.562, 75.119),
    # Rajasthan
    "ganganagar": (29.904, 73.877), "hanumangarh": (29.582, 74.329), "bikaner": (28.022, 73.312),
    "churu": (28.297, 74.967), "jhunjhunu": (28.130, 75.399), "sikar": (27.610, 75.140),
    "alwar": (27.553, 76.635), "bharatpur": (27.217, 77.490), "dholpur": (26.702, 77.894),
    "karauli": (26.498, 77.016), "dausa": (26.894, 76.334), "jaipur": (26.912, 75.787),
    "ajmer": (26.450, 74.640), "tonk": (26.166, 75.789), "sawaimadhopur": (26.024, 76.346),
    "bundi": (25.441, 75.640), "kota": (25.213, 75.865), "baran": (25.100, 76.513),
    "jhalawar": (24.597, 76.161), "chittorgarh": (24.888, 74.623), "bhilwara": (25.347, 74.641),
    "rajsamand": (25.072, 73.880), "udaipur": (24.585, 73.712), "pratapgarh": (24.031, 74.778),
    "banswara": (23.546, 74.434), "dungarpur": (23.842, 73.715), "nagaur": (27.203, 73.734),
    "jodhpur": (26.238, 73.024), "pali": (25.771, 73.323), "sirohi": (24.885, 72.858),
    "jalore": (25.345, 72.616), "barmer": (25.750, 71.393), "jaisalmer": (26.915, 70.908),
}
_DISTRICT_ALIASES = {
    "tarntaran": ["tarntaran"], "ferozpur": ["ferozpur", "ferozepur", "firozpur"],
    "bathinda": ["bathinda", "bhatinda"], "muktsar": ["muktsar"],
    "nawanshahr": ["nawanshahr", "shahidbhagatsinghnagar", "sbsnagar"],
    "rupnagar": ["rupnagar", "ropar"], "mohali": ["mohali", "sasnagar", "sahibzadaajitsinghnagar"],
    "fatehgarh": ["fatehgarh"], "hisar": ["hisar", "hissar"], "jhajjar": ["jhajjar", "jhajar"],
    "gurgaon": ["gurgaon", "gurugram"], "nuh": ["nuh", "mewat"], "sonipat": ["sonipat", "sonepat"],
    "yamunanagar": ["yamunanagar"], "mahendragarh": ["mahendragarh", "narnaul"],
    "ganganagar": ["ganganagar"], "sirmaur": ["sirmaur", "nahan"], "kangra": ["kangra", "dharamshala"],
    "delhi": ["delhi"], "chittorgarh": ["chittorgarh", "chittor"],
}


def _key(text: str) -> str:
    return re.sub(r"[^a-z]", "", str(text or "").lower())


def district_coords(district: str, market: str = ""):
    """(lat, lon) of an Agmarknet district (or of the market's town), else None."""
    for text in (district, market):
        k = _key(text)
        if not k:
            continue
        if k in DISTRICT_COORDS:
            return DISTRICT_COORDS[k]
        for canon, aliases in _DISTRICT_ALIASES.items():
            if any(a in k for a in aliases):
                return DISTRICT_COORDS[canon]
        for canon in DISTRICT_COORDS:  # e.g. "Ropar (Rupnagar)", "Sri Muktsar Sahib"
            if len(canon) >= 4 and canon in k:
                return DISTRICT_COORDS[canon]
    return None


def haversine_km(a, b) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(h))


def _place_coords(mandi: str):
    m = ALL_MANDIS.get(mandi) or {}
    if "lat" in m and "lon" in m:
        return (m["lat"], m["lon"])
    return DISTRICT_COORDS.get(_key(mandi))


def road_km(center: str, coords) -> int:
    """Estimated road km from a config.py mandi to a point: straight line x ROAD_FACTOR, to the nearest 5 km."""
    c = _place_coords(center)
    if c is None or coords is None:
        return None
    return int(5 * round(haversine_km(c, coords) * ROAD_FACTOR / 5))





def _today() -> date:
    return date.today()


# ── Market history (data/processed/real_history_markets.csv) ─────────────────
_hist = {"key": None, "data": None}


def _norm_market(name: str) -> str:
    """'Rayya(Sathiala) APMC' and 'Rayya(Sathiala)' are the same market."""
    s = re.sub(r"\bapmc\b", "", str(name or "").lower())
    return re.sub(r"[^a-z0-9()]", "", s)


def _history() -> dict | None:
    """{(crop, mandi): [{market, district, state, date, price}]} or None if the file is missing."""
    try:
        st = MARKETS_PATH.stat()
    except OSError:
        return None
    key = (str(MARKETS_PATH), st.st_mtime, st.st_size)
    if _hist["key"] == key:
        return _hist["data"]
    data = {}
    try:
        with open(MARKETS_PATH, encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                try:
                    d = datetime.strptime(r["date"][:10], "%Y-%m-%d").date()
                    price = float(r["price"])
                except (KeyError, ValueError, TypeError):
                    continue
                if price <= 0:
                    continue
                data.setdefault((r.get("crop", "").strip(), r.get("mandi", "").strip()), []).append(
                    {"market": r.get("market", "").strip(), "district": r.get("district", "").strip(),
                     "state": r.get("state", "").strip(), "date": d, "price": price})
    except OSError as e:
        logging.warning(f"[nearest_mandi] market history unreadable: {e}")
        return None
    _hist.update(key=key, data=data)
    return data


def _excluded() -> set:
    try:
        from chat_scope import excluded_pairs
        return excluded_pairs()
    except Exception:  # pragma: no cover
        return set()


def _real_mode() -> bool:
    try:
        from chat_scope import get_data_source
        return get_data_source() == "real"
    except Exception:  # pragma: no cover
        return False


def district_markets(crop: str, mandi: str, today: date | None = None) -> list:
    """Latest price per market of the mandi's district, newest first (level 1)."""
    hist = _history() or {}
    today = today or _today()
    groups = {}
    for r in hist.get((crop, mandi), []):
        k = _norm_market(r["market"])
        cur = groups.get(k)
        if cur is None or r["date"] > cur["date"] or (r["date"] == cur["date"] and r["price"] > cur["price"]):
            groups[k] = r
    out = []
    for r in sorted(groups.values(), key=lambda x: (x["date"], x["price"]), reverse=True):
        age = (today - r["date"]).days
        out.append({"market": r["market"], "district": r["district"], "price_rs_qtl": r["price"],
                    "date": r["date"].isoformat(), "days_old": age, "stale": age > FRESH_DAYS,
                    "source": "Agmarknet history"})
    return out


def _latest(crop: str, mandi: str):
    """Best-paying market on the mandi's latest day in the history, or None."""
    rows = (_history() or {}).get((crop, mandi), [])
    if not rows:
        return None
    last = max(r["date"] for r in rows)
    return max((r for r in rows if r["date"] == last), key=lambda r: r["price"])


def has_recent_data(crop: str, mandi: str, excluded: set | None = None, today: date | None = None) -> bool:
    """Enough real data and a price within FRESH_DAYS days (history check only in real-data mode)."""
    excluded = _excluded() if excluded is None else excluded
    if (crop, mandi) in excluded:
        return False
    if not _real_mode() or _history() is None:
        return True
    last = _latest(crop, mandi)
    return bool(last) and ((today or _today()) - last["date"]).days <= FRESH_DAYS


def needs_fallback(crop: str, mandi: str, excluded: set | None = None) -> bool:
    return bool(crop and mandi) and not has_recent_data(crop, mandi, excluded)


# ── Live prices (levels 2 and 3) ──────────────────────────────────────────────
def _states_of(mandi: str) -> list:
    st = (ALL_MANDIS.get(mandi) or {}).get("state", "Punjab")
    return _STATE_ALIASES.get(mandi, []) + ([st] if st != "Delhi" else [])


def live_state_markets(crop: str, center: str) -> dict:
    """Today's Agmarknet price in every market of the center mandi's state, nearest first (level 2)."""
    states = _states_of(center)
    try:
        import live_prices
        region = live_prices.get_live_region_rows(crop, states)
    except Exception as e:
        logging.warning(f"[nearest_mandi] live state lookup failed: {e}")
        return {"state": states[0] if states else "", "markets": [], "api_ok": False, "date": None}
    groups = {}
    for r in region.get("rows") or []:
        groups.setdefault((r["market"], r["district"]), []).append(r)
    out = []
    for (market, district), rows in groups.items():
        best = max(rows, key=lambda x: x["modal_price_rs_qtl"])
        km = road_km(center, district_coords(district, market))
        out.append({"market": market, "district": district, "state": best.get("state", ""),
                    "price_rs_qtl": float(best["modal_price_rs_qtl"]), "date": _iso(best.get("arrival_date")),
                    "distance_km": km, "distance_approx": True, "config_mandi": best.get("config_mandi"),
                    "source": "Agmarknet live"})
    out.sort(key=lambda o: (o["distance_km"] is None, o["distance_km"] or 0, -o["price_rs_qtl"]))
    return {"state": states[-1] if states else "", "markets": out[:MAX_LIVE_MARKETS],
            "api_ok": bool(region.get("api_ok")), "date": out[0]["date"] if out else None}


def _iso(ddmmyyyy) -> str | None:
    try:
        d, m, y = str(ddmmyyyy).strip().split("/")
        return date(int(y), int(m), int(d)).isoformat()
    except Exception:
        return None


def _live_by_mandi(crop: str) -> dict:
    """{config mandi: best live row today} from live_prices.get_live_mandi_prices (cached, prefetched)."""
    try:
        import live_prices
        live = live_prices.get_live_mandi_prices(crop)
    except Exception as e:
        logging.warning(f"[nearest_mandi] live mandi lookup failed: {e}")
        return {}
    out = {}
    for r in live.get("prices") or []:
        m = r.get("mandi")
        if m and (m not in out or r["modal_price_rs_qtl"] > out[m]["modal_price_rs_qtl"]):
            out[m] = r
    return out


def _config_km(center: str, mandi: str) -> int | None:
    if get_distance_km is not None:
        try:
            return int(get_distance_km(center, mandi, use_osrm=False))
        except Exception:  # pragma: no cover
            pass
    return road_km(center, _place_coords(mandi))


def nearest_mandis(crop: str, center: str, qty: float | None, excluded: set) -> list:
    """Config.py mandis with recent data, nearest first, each costed from the center (level 3)."""
    from live_sell import sell_today_costs
    live = _live_by_mandi(crop)
    out = []
    for m in ALL_MANDIS:
        if m == center or (crop, m) in excluded:
            continue
        price = when = market = None
        src = None
        if m in live:
            r = live[m]
            price, when, market, src = float(r["modal_price_rs_qtl"]), _iso(r.get("arrival_date")), r["market"], "live"
        elif has_recent_data(crop, m, excluded):
            last = _latest(crop, m) if _real_mode() else None
            if last:
                price, when, market, src = last["price"], last["date"].isoformat(), last["market"], "history"
            else:  # no market history file (or synthetic mode): the model's latest real price
                try:
                    from chat_engine import tool_get_price_forecast
                    f = tool_get_price_forecast(crop, m)
                    if "error" not in f and f.get("current_price_rs_qtl") is not None:
                        price, src = float(f["current_price_rs_qtl"]), "model"
                except Exception:  # pragma: no cover
                    pass
        if price is None:
            continue
        km = _config_km(center, m)
        if km is None:
            continue
        costs = sell_today_costs(crop, center, m, price, km)
        row = {"mandi": m, "market": market, "price_rs_qtl": price, "date": when, "source": src,
               "distance_km": km, **costs}
        if qty:
            row["total_net_rs"] = round(costs["net_per_qtl"] * qty, 2)
        out.append(row)
    out.sort(key=lambda o: (o["distance_km"], -o["net_per_qtl"]))
    best = max(out, key=lambda o: o["net_per_qtl"]) if out else None
    for o in out:
        o["is_best"] = o is best
    return out


# ── Tool ─────────────────────────────────────────────────────────────────────
def tool_get_nearby_options(crop: str, mandi: str = None, quantity_qtl: float = None) -> dict:
    """
    Fallback chain for a crop at a mandi with no current data (or a "nearest mandi?" question):
    same-district markets, today's live prices in the state, nearest config.py mandis with recent
    data (costed, best marked), wheat MSP reference. See the module docstring.
    """
    crop = (crop or "").strip().title()
    center = (mandi or DEFAULT_BUY_MANDI).strip().title()
    if crop not in CROPS:
        return {"error": f"Crop '{crop}' is not supported. Supported: {list(CROPS)}"}
    if center not in ALL_MANDIS:
        return {"error": f"Mandi '{center}' is not supported. Supported: {list(ALL_MANDIS)}"}
    try:
        qty = float(quantity_qtl) if quantity_qtl not in (None, "") else None
    except (TypeError, ValueError):
        qty = None
    if qty is not None and not 0 < qty <= 100000:
        qty = None
    excluded = _excluded()
    today = _today()
    district = district_markets(crop, center, today)
    origin_current = has_recent_data(crop, center, excluded, today)
    live_state = live_state_markets(crop, center)
    nearest = nearest_mandis(crop, center, qty, excluded)
    out = {
        "crop": crop, "mandi": center, "quantity_qtl": qty, "as_of": today.isoformat(),
        "origin_has_current_data": origin_current,
        "origin_last": district[0] if district else None,
        "district_markets": district[:MAX_DISTRICT_MARKETS],
        "live_state": live_state,
        "nearest": nearest,
        "best": next((o for o in nearest if o["is_best"]), None),
        "fresh_days": FRESH_DAYS,
        "method": "net per quintal = price - transport (config.py Rs/qtl/km x road km) - 2% mandi fee - loading "
                  "- transit loss (crop_costs.py); live markets' km = straight line from district HQ x "
                  f"{ROAD_FACTOR} (approximate)",
    }
    if crop == "Wheat":
        out["msp"] = {"msp_rs_qtl": WHEAT_MSP_RS_QTL, "season": WHEAT_MSP_SEASON, "source": WHEAT_MSP_SOURCE,
                      "procurement_months": list(WHEAT_PROCUREMENT_MONTHS)}
    out["nothing"] = not (district or live_state["markets"] or nearest)
    if out["nothing"]:
        out["alternatives"] = _alternatives(crop, center, excluded)
        # nearest mandi that has at least some (older or model) data for this crop: offered as a tap chip
        cands = [(m, _config_km(center, m)) for m in ALL_MANDIS if m != center and (crop, m) not in excluded]
        cands = [c for c in cands if c[1] is not None]
        out["nearest_any"] = ({"mandi": min(cands, key=lambda c: c[1])[0], "distance_km": min(cands, key=lambda c: c[1])[1]}
                              if cands else None)
    return out


def _alternatives(crop: str, center: str, excluded: set) -> list:
    """What does have data: other crops at the center mandi, nearest first is the center itself."""
    return [c for c in CROPS if c != crop and has_recent_data(c, center, excluded)]


# ── When to use the fallback ─────────────────────────────────────────────────
_NEAREST_WORDS = ["nearest", "nearby", "near by", "near me", "closest", "close by", "aas paas", "aaspaas",
                  "aas-paas", "paas wali", "paas vali", "paas ki mandi", "paas ke", "paas mein", "najdeek",
                  "najdik", "nazdeek", "nazdik", "najdiki", "nazdeeki", "kareeb", "kareebi", "nede",
                  "नज़दीक", "नजदीक", "आसपास", "आस पास", "आस-पास", "पास वाली", "पास की मंडी", "पास के",
                  "पास में", "करीब", "क़रीब", "करीबी", "ਨੇੜੇ", "ਨੇੜਲੀ", "ਨੇੜਲੀਆਂ", "ਨਜ਼ਦੀਕ", "ਨਜ਼ਦੀਕੀ",
                  "ਨਜਦੀਕ", "ਲਾਗੇ", "ਆਸ ਪਾਸ", "ਆਸ-ਪਾਸ"]


def asks_nearby(message: str) -> bool:
    """'nearest mandi', 'aas paas', 'najdeek', 'ਨੇੜੇ ਦੀ ਮੰਡੀ', 'नज़दीकी मंडी' (bare 'paas' = 'have', not near)."""
    from chat_scope import normalize_text
    text = normalize_text(message)
    for w in _NEAREST_WORDS:
        if w.isascii():
            if re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", text):
                return True
        elif w in text:
            return True
    return False


def fallback_center(p: dict, message: str, excluded: set | None = None) -> str | None:
    """
    The mandi to fall back from, or None when the normal answer applies.
    p = offline_bot.parse(...) result. A mandi named in the message wins; else the origin
    (from the message, the conversation, or the assumed default).
    """
    crop = p.get("crop")
    if not crop or p.get("intent") in ("mandi_overview", "msp", "greeting", "thanks", "help_me", "general"):
        return None  # questions that need no crop are answered elsewhere (mandi_overview.py, general_chat.py)
    excluded = _excluded() if excluded is None else excluded
    from chat_scope import find_mandis
    named = find_mandis(message)
    if p.get("intent") == "nearby":
        return next((m for m in named if m in BUY_MANDIS), None) or p.get("origin_mandi") or DEFAULT_BUY_MANDI
    if p.get("intent") in ("live_price", "model_info"):
        named_bad = [m for m in named if needs_fallback(crop, m, excluded)]
        return named_bad[0] if named_bad else None
    if named:
        bad = [m for m in named if needs_fallback(crop, m, excluded)]
        return bad[0] if bad else None
    origin = p.get("origin_mandi") or DEFAULT_BUY_MANDI
    return origin if needs_fallback(crop, origin, excluded) else None


# ── Reply (offline bot) ──────────────────────────────────────────────────────
_STATE_NAMES = {
    "hi": {"Punjab": "पंजाब", "Haryana": "हरियाणा", "Rajasthan": "राजस्थान", "NCT of Delhi": "दिल्ली",
           "Chandigarh": "चंडीगढ़", "Himachal Pradesh": "हिमाचल प्रदेश"},
    "pa": {"Punjab": "ਪੰਜਾਬ", "Haryana": "ਹਰਿਆਣਾ", "Rajasthan": "ਰਾਜਸਥਾਨ", "NCT of Delhi": "ਦਿੱਲੀ",
           "Chandigarh": "ਚੰਡੀਗੜ੍ਹ", "Himachal Pradesh": "ਹਿਮਾਚਲ ਪ੍ਰਦੇਸ਼"},
}


def state_name(state: str, lang: str) -> str:
    return _STATE_NAMES.get(lang, {}).get(state, state)


def fmt_date(iso: str | None, lang: str) -> str:
    from lang_data import t
    if not iso:
        return ""
    try:
        d = date.fromisoformat(str(iso)[:10])
    except ValueError:
        return str(iso)
    return f"{d.day} {t(lang, 'nf_months').split(',')[d.month - 1]} {d.year}"


def _money(v) -> str:
    from chat_scope import fmt_inr
    v = float(v)
    return fmt_inr(v, 0 if v == int(v) else 2)


def _said_before(line: str, history: list | None) -> bool:
    return any(h.get("role") == "assistant" and line in (h.get("content") or "") for h in history or [])


def status_line(res: dict, lang: str) -> str | None:
    """'Amritsar: no current wheat trade (last ₹2,590 on 25 May 2026, Majitha APMC).' or None."""
    from chat_scope import local_name
    from lang_data import t
    if res.get("origin_has_current_data"):
        return None
    crop, place = local_name(res["crop"], lang), local_name(res["mandi"], lang)
    last = res.get("origin_last")
    if last:
        return t(lang, "nf_status", place=place, crop=crop, price=_money(last["price_rs_qtl"]),
                 date=fmt_date(last["date"], lang), market=last["market"])
    return t(lang, "nf_status_none", place=place, crop=crop)


def msp_line(res: dict, lang: str) -> str | None:
    from lang_data import t
    msp = res.get("msp")
    if not msp:
        return None
    return t(lang, "nf_msp", season=msp["season"], msp=_money(msp["msp_rs_qtl"]), source=msp["source"])


def _total(o, qty, lang) -> str:
    from lang_data import t
    if qty and "total_net_rs" in o:
        return t(lang, "nf_total", amt=_money(o["total_net_rs"]), qty=t(lang, "qty", q=f"{qty:g}"))
    return ""


def near_label(o: dict, lang: str) -> str:
    from chat_scope import local_name
    name = local_name(o["mandi"], lang)
    return f"{name} ({o['market']})" if o.get("market") and o["source"] != "model" else name


def source_label(o: dict, lang: str) -> str:
    from lang_data import t
    if o["source"] == "model":
        return t(lang, "nf_src_model")
    key = "nf_src_live" if o["source"] == "live" else "nf_src_hist"
    return t(lang, key, date=fmt_date(o.get("date"), lang))


def build_reply(res: dict, lang: str, history: list | None = None, origin_assumed: bool = False) -> str:
    """Offline reply in `lang`: every level that has data, in order. Numbers only from `res`."""
    from chat_scope import local_name
    from lang_data import t
    crop, place = local_name(res["crop"], lang), local_name(res["mandi"], lang)
    qty = res.get("quantity_qtl")
    lines = []
    st = status_line(res, lang)
    if st and not _said_before(st, history):
        lines.append(st)
    if origin_assumed:
        lines.append(t(lang, "nf_assumed", place=place))

    if res["nothing"]:
        line = t(lang, "nf_nothing", crop=crop, place=place)
        if not _said_before(line, history):
            lines.append(line)
        alts = res.get("alternatives") or []
        if alts:
            lines.append(t(lang, "nf_alts", place=place, crops=", ".join(local_name(c, lang) for c in alts)))
        else:
            from chat_scope import supported_list_text
            lines.append(supported_list_text(lang))
        m = msp_line(res, lang)
        if m:
            lines.append(m)
        return "\n".join(lines)

    # 1. Same-district markets
    if res["district_markets"]:
        lines.append(t(lang, "nf_district_head", place=place))
        for d in res["district_markets"]:
            key = "nf_district_stale" if d["stale"] else "nf_district_fresh"
            lines.append(t(lang, key, market=d["market"], price=_money(d["price_rs_qtl"]),
                           date=fmt_date(d["date"], lang)))
    # 2. Today's live prices in the state
    ls = res["live_state"]
    if ls["markets"]:
        lines.append(t(lang, "nf_live_head", state=state_name(ls["state"], lang), date=fmt_date(ls["date"], lang)))
        for o in ls["markets"]:
            km = "" if o["distance_km"] is None else t(lang, "nf_km_approx", km=o["distance_km"])
            lines.append(t(lang, "nf_live_line", market=o["market"], district=o["district"],
                           price=_money(o["price_rs_qtl"]), km=km))
    else:
        line = t(lang, "nf_live_none", crop=crop, state=state_name(ls["state"], lang) or place)
        if not _said_before(line, history):
            lines.append(line)
    # 3. Nearest mandis with recent data, best marked
    if res["nearest"]:
        lines.append(t(lang, "nf_near_head", crop=crop, place=place))
        for i, o in enumerate(res["nearest"], 1):
            lines.append(t(lang, "nf_near_line", i=i, mandi=near_label(o, lang), km=o["distance_km"],
                           price=_money(o["price_rs_qtl"]), src=source_label(o, lang),
                           net=_money(o["net_per_qtl"]), total=_total(o, qty, lang))
                         + (" 🏆" if o["is_best"] else ""))
        b = res["best"]
        lines.append(t(lang, "nf_best", mandi=local_name(b["mandi"], lang), km=b["distance_km"],
                       net=_money(b["net_per_qtl"]), total=_total(b, qty, lang)))
        lines.append(t(lang, "nf_costs_note"))
    # 4. Wheat MSP reference
    m = msp_line(res, lang)
    if m:
        lines.append(m)
    return "\n".join(lines)


def answer(p: dict, center: str, history: list | None, tools: list, results: list) -> str:
    """Offline handler: run the tool for `center`, record it, return the localized reply."""
    L = p.get("lang", "en")
    args = {"crop": p["crop"], "mandi": center, "quantity_qtl": p.get("quantity_qtl")}
    res = tool_get_nearby_options(**args)
    tools.append("get_nearby_options")
    results.append({"tool": "get_nearby_options", "args": args, "result": res})
    if "error" in res:
        from lang_data import t
        return t(L, "generic_err")
    assumed = bool(p.get("origin_assumed")) and center == (p.get("origin_mandi") or DEFAULT_BUY_MANDI)
    return build_reply(res, L, history, origin_assumed=assumed)
