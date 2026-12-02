"""
nearest_mandi.py
================
Nearest-mandi fallback for the AgriBot chat layer.

When the farmer's mandi has no usable price data for a crop (e.g. Wheat at Amritsar,
excluded by main_real.py for too little real Agmarknet data), or when the farmer asks
for the "nearest / nearby mandi", the bot does not stop at "no data". It looks at ALL
price data it can reach and answers with the nearest markets that do have a price:

  1. Today's real Agmarknet prices in EVERY market of Punjab and the neighbouring states
     (live_prices.get_live_region_rows), not only the 7 config.py mandis. Each market is
     placed by its district headquarters' coordinates (DISTRICT_COORDS below) and its
     distance is estimated as straight-line km x ROAD_FACTOR (shown with "~").
  2. The model's price forecast at every config.py mandi that has enough data
     (chat_engine.tool_get_price_forecast), with the road km from config.py.

Each option is costed like live_sell.py (transport, mandi fee, loading, transit spoilage),
so every number in the reply comes from a tool result. The reply names the nearest
market with data and how far away it is, then the best net return.
"""

import logging
import math
import re

try:
    from config import ALL_MANDIS, BUY_MANDIS, DEFAULT_BUY_MANDI, get_distance_km
except ImportError:  # pragma: no cover - keep the chat alive without config.py
    ALL_MANDIS = {
        "Amritsar": {"lat": 31.6340, "lon": 74.8723}, "Jalandhar": {"lat": 31.3260, "lon": 75.5762},
        "Ludhiana": {"lat": 30.9010, "lon": 75.8573}, "Phagwara": {"lat": 31.2240, "lon": 75.7708},
        "Delhi": {"lat": 28.7041, "lon": 77.1025}, "Chandigarh": {"lat": 30.7333, "lon": 76.7794},
        "Jaipur": {"lat": 26.9124, "lon": 75.7873},
    }
    BUY_MANDIS = {m: ALL_MANDIS[m] for m in ("Amritsar", "Jalandhar", "Ludhiana", "Phagwara")}
    DEFAULT_BUY_MANDI = "Amritsar"
    get_distance_km = None

ROAD_FACTOR = 1.25      # road km ~ 1.25 x straight-line km on Punjab/Haryana/Rajasthan roads
TOP_N = 3               # nearest markets listed in the reply
MAX_KM = 700            # farther markets are not a realistic trip for a farmer (Jaipur from Amritsar ~650 km)
DEFAULT_QTY = 10.0
# Agmarknet state names searched for live prices (Punjab and its neighbours).
NEARBY_STATES = ["Punjab", "Haryana", "Chandigarh", "NCT of Delhi", "Himachal Pradesh",
                 "Rajasthan", "Jammu and Kashmir"]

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


def _config_km(center: str, mandi: str) -> int:
    if get_distance_km is not None:
        try:
            return int(get_distance_km(center, mandi, use_osrm=False))
        except Exception:  # pragma: no cover
            pass
    return road_km(center, _place_coords(mandi))


def _costs(crop, center, name, price, km):
    from live_sell import sell_today_costs
    return sell_today_costs(crop, center, name, price, km)


# ── Tool ─────────────────────────────────────────────────────────────────────
def tool_get_nearest_mandi_options(crop: str, origin_mandi: str = "Amritsar", quantity_qtl: float = None,
                                   excluded: set | None = None) -> dict:
    """
    Nearest markets that have a price for `crop`, measured from `origin_mandi`, using every
    data source the chat has: today's real Agmarknet prices in all markets of Punjab and the
    neighbouring states, and the model's forecast at config.py mandis with enough data.
    Options are sorted nearest first; each carries price, distance and net per quintal after
    transport, mandi fee, loading and transit spoilage (the live_sell.py method).
    """
    crop = (crop or "").strip().title()
    center = (origin_mandi or DEFAULT_BUY_MANDI).strip().title()
    if excluded is None:
        from chat_scope import excluded_pairs
        excluded = excluded_pairs()
    try:
        qty = float(quantity_qtl) if quantity_qtl else None
    except (TypeError, ValueError):
        qty = None
    if qty is not None and not 0 < qty <= 100000:
        qty = None

    origin_has_data = (crop, center) not in excluded
    options, live_mandis, failed, live_date = [], set(), [], None
    # 1) Today's real prices in every nearby market (grouped by market, best-paying variety).
    try:
        import live_prices
        region = live_prices.get_live_region_rows(crop, NEARBY_STATES)
        failed = region.get("failed_states") or []
        groups = {}
        for r in region.get("rows") or []:
            groups.setdefault((r["market"], r["district"], r["state"]), []).append(r)
        for (market, district, state), rows in groups.items():
            best = max(rows, key=lambda x: x["modal_price_rs_qtl"])
            cfg = best.get("config_mandi")
            own = cfg == center or (_key(district) == _key(center) and cfg in (None, center))
            if own and origin_has_data:
                continue  # "nearest mandi" means another market than the farmer's own
            coords = district_coords(district, market)
            if coords is None:
                continue
            km = road_km(center, coords)
            if km is None:
                continue
            price = float(best["modal_price_rs_qtl"])
            if cfg:
                live_mandis.add(cfg)
            options.append({
                "name": market, "district": district, "state": state, "config_mandi": cfg,
                "source": "live", "price_rs_qtl": price, "date": best.get("arrival_date"),
                "distance_km": km, "distance_approx": True,
                "range_min_rs_qtl": float(min(x["min_price_rs_qtl"] for x in rows)),
                "range_max_rs_qtl": float(max(x["max_price_rs_qtl"] for x in rows)),
            })
            live_date = live_date or best.get("arrival_date")
    except Exception as e:  # live prices are a bonus: the forecast part still answers
        logging.warning(f"[nearest_mandi] live region lookup failed: {e}")

    # 2) Model forecast at config.py mandis with enough data (and no live row today).
    try:
        from chat_engine import tool_get_price_forecast
    except Exception:  # pragma: no cover
        tool_get_price_forecast = None
    for m in ALL_MANDIS:
        if m == center or (crop, m) in excluded or m in live_mandis or tool_get_price_forecast is None:
            continue
        try:
            f = tool_get_price_forecast(crop, m)
        except Exception:  # pragma: no cover
            continue
        if "error" in f or f.get("forecast_price_rs_qtl") is None:
            continue
        options.append({
            "name": m, "district": m, "state": (ALL_MANDIS.get(m) or {}).get("state", ""), "config_mandi": m,
            "source": "forecast", "price_rs_qtl": float(f["forecast_price_rs_qtl"]),
            "days_ahead": f.get("days_ahead"), "distance_km": _config_km(center, m), "distance_approx": False,
        })

    for o in options:
        o.update(_costs(crop, center, o["name"], o["price_rs_qtl"], o["distance_km"]))
        if qty:
            o["total_net_rs"] = round(o["net_per_qtl"] * qty, 2)
    options = [o for o in options if o["distance_km"] is not None and o["distance_km"] <= MAX_KM]
    options.sort(key=lambda o: (o["distance_km"], -o["net_per_qtl"]))
    nearest = options[:TOP_N]
    best = max(options, key=lambda o: o["net_per_qtl"]) if options else None
    return {
        "crop": crop, "origin_mandi": center, "quantity_qtl": qty,
        "origin_has_data": origin_has_data,
        "nearest": nearest, "best": best, "options_count": len(options),
        "live_date": live_date, "failed_states": failed,
        "method": "distance = road km (config.py) for listed mandis, else straight line from district HQ x "
                  f"{ROAD_FACTOR}; net = price - transport - 2% mandi fee - loading - transit spoilage",
        "source": "Agmarknet (data.gov.in) live prices + model forecast",
    }


# ── Chat answer ──────────────────────────────────────────────────────────────
_NEAREST_WORDS = ["nearest", "nearby", "near me", "near by", "closest", "close by", "aas paas", "aaspaas",
                  "paas ki mandi", "paas wali", "paas vali", "paas mein", "najdik", "nazdeek", "nazdik",
                  "najdeek", "kareeb", "karib", "nede", "nerhe",
                  "नज़दीक", "नजदीक", "नज़दीकी", "नजदीकी", "आसपास", "आस पास", "पास की मंडी", "पास वाली",
                  "पास में", "करीब", "क़रीब", "ਨੇੜੇ", "ਨੇੜਲੀ", "ਨਜ਼ਦੀਕ", "ਨਜ਼ਦੀਕੀ", "ਨਜਦੀਕ", "ਲਾਗੇ"]


def asks_nearest(message: str) -> bool:
    from chat_scope import normalize_text
    text = normalize_text(message)
    for w in _NEAREST_WORDS:
        if w.isascii():
            if re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", text):
                return True
        elif w in text:
            return True
    return False


def _money(v) -> str:
    from chat_scope import fmt_inr
    v = float(v)
    return fmt_inr(v, 0 if v == int(v) else 2)


def _label(o, lang) -> str:
    from chat_scope import local_name
    from lang_data import t
    if o["source"] == "forecast":
        return local_name(o["name"], lang)
    return t(lang, "nb_market", market=o["name"], district=o["district"], state=o["state"])


def _km(o) -> str:
    return ("~" if o["distance_approx"] else "") + str(o["distance_km"])


def build_reply(res: dict, lang: str, origin_assumed: bool = False, show_net: bool = True) -> str:
    from chat_scope import local_name
    from lang_data import t
    crop, center = local_name(res["crop"], lang), local_name(res["origin_mandi"], lang)
    near, best, qty = res["nearest"], res["best"], res.get("quantity_qtl")
    lines = []
    if res["origin_has_data"]:
        lines.append(t(lang, "nb_head_asked", crop=crop, place=center))
    else:
        lines.append(t(lang, "nb_head_nodata", crop=crop, place=center))
    if origin_assumed:
        lines.append(t(lang, "nb_assumed", place=center))
    first = near[0]
    lines.append(t(lang, "nb_nearest", name=_label(first, lang), km=_km(first), place=center))
    for i, o in enumerate(near, 1):
        kind = (t(lang, "nb_live", date=o.get("date") or "") if o["source"] == "live"
                else t(lang, "nb_forecast"))
        line = t(lang, "nb_line", i=i, name=_label(o, lang), km=_km(o), kind=kind, price=_money(o["price_rs_qtl"]))
        if show_net:
            line += " " + t(lang, "nb_net", net=_money(o["net_per_qtl"]))
            if qty and "total_net_rs" in o:
                line += " " + t(lang, "nb_total", amt=_money(o["total_net_rs"]), qty=t(lang, "qty", q=f"{qty:g}"))
        lines.append(line)
    if show_net and best and best not in near:
        extra = (" " + t(lang, "nb_total", amt=_money(best["total_net_rs"]), qty=t(lang, "qty", q=f"{qty:g}"))
                 if qty and "total_net_rs" in best else "")
        lines.append(t(lang, "nb_best", name=_label(best, lang), km=_km(best),
                       net=_money(best["net_per_qtl"])) + extra)
    if any(o["distance_approx"] for o in near + ([best] if best else [])):
        lines.append(t(lang, "nb_km_note"))
    if any(o["source"] == "forecast" for o in near):
        lines.append(t(lang, "disclaimer"))
    return "\n".join(lines)


def nearest_answer(message: str, history: list | None = None, lang: str = "en",
                   override: dict | None = None) -> dict | None:
    """
    Answer with the nearest markets that have data when (a) the farmer's mandi (or a mandi they
    named) has no usable data for the crop, or (b) they ask for the nearest/nearby mandi.
    Returns {"reply", "tools_used", "tool_results"} or None when the normal flow should answer.
    """
    from chat_scope import (SUPPORTED_BUY_MANDIS, excluded_pairs, excluded_reply, find_mandis)
    try:
        from offline_bot import parse
        p = parse(message, history or [], lang, override=override)
    except Exception:
        return None
    crop = p.get("crop")
    if not crop:
        return None
    excluded = excluded_pairs()
    asked = asks_nearest(message)
    named = find_mandis(message)
    if override and override.get("origin_mandi"):
        named = [override["origin_mandi"]] + named
    bad = [m for m in named if (crop, m) in excluded]
    if p.get("intent") in ("live_price", "model_info") and not asked and not bad:
        return None  # today's price in every mandi / model accuracy need no origin mandi
    origin = (next((m for m in named if m in SUPPORTED_BUY_MANDIS), None)
              or p.get("origin_mandi") or DEFAULT_BUY_MANDI)
    assumed = not any(m in SUPPORTED_BUY_MANDIS for m in named) and not p.get("origin_mandi")
    if not bad and not named and (crop, origin) in excluded:
        bad = [origin]
    if not bad and not asked:
        return None
    center = bad[0] if bad else origin
    show_net = center in SUPPORTED_BUY_MANDIS  # costs are from the farmer's own mandi
    args = {"crop": crop, "origin_mandi": center, "quantity_qtl": p.get("quantity_qtl")}
    try:
        res = tool_get_nearest_mandi_options(excluded=excluded, **args)
    except Exception as e:
        logging.exception(f"[nearest_mandi] failed: {e}")
        res = None
    if not res or not res["nearest"]:
        if bad:  # truly nothing anywhere: the honest reply, once
            return {"reply": excluded_reply(crop, center, lang, excluded), "tools_used": [], "tool_results": []}
        return None
    return {"reply": build_reply(res, lang, origin_assumed=assumed and center == origin, show_net=show_net),
            "tools_used": ["get_nearest_mandi_options"],
            "tool_results": [{"tool": "get_nearest_mandi_options", "args": args, "result": res}]}
