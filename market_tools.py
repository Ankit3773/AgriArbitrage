"""
market_tools.py
===============
Market tools for any commodity and any of our 7 mandis (2026-12-03). Used by Gemini (TOOL_DEFS in
chat_engine.py) and by the offline answers (farmer_answers.py). Every number carries its source and date.

  tool_get_price(crop, mandi)            today's price of ANY commodity reported in the mandi's district
                                         (cauliflower, paddy, ...). Our 4 crops also get "last reported"
                                         when there is no trade today; forecasts exist only for our 4 crops.
  tool_compare_mandis(crop, mandis, origin)
                                         price, date, source and distance for 2+ mandis (or "nearby"),
                                         the highest flagged.
  tool_get_mandi_info(mandi)             the markets of the mandi's district from
                                         data/processed/real_history_markets.csv (crops, last trade date).
                                         Timings, holidays and phone numbers are NOT in our data.

Live rows come from live_prices.get_live_district_rows (one call per district, cached 30 min) through
mandi_overview.tool_get_mandi_overview, so a question never costs more than one live call per district.
data/ is read-only.
"""

import logging
import re
from datetime import date

import mandi_overview as mo
import nearest_mandi as nm

LIVE_SOURCE = "Agmarknet live (data.gov.in)"
HISTORY_SOURCE = "Agmarknet history (data/processed/real_history_markets.csv)"
FRESH_DAYS = 14
NEARBY_COUNT = 4            # "nearby": the origin and the 3 nearest of our other mandis

# Commodities a farmer may name -> words (en / Hinglish / hi / pa) and a test on the Agmarknet name.
# key: (match on the lower-cased Agmarknet commodity, hi name, pa name, words)
COMMODITIES = {
    "Cauliflower": ("cauliflower", "फूलगोभी", "ਫੁੱਲ ਗੋਭੀ",
                    ["cauliflower", "phool gobhi", "phoolgobhi", "gobhi", "gobi", "फूलगोभी", "फूल गोभी", "गोभी",
                     "ਫੁੱਲ ਗੋਭੀ", "ਫੁੱਲਗੋਭੀ", "ਗੋਭੀ"]),
    "Cabbage": ("cabbage", "पत्ता गोभी", "ਬੰਦ ਗੋਭੀ",
                ["cabbage", "patta gobhi", "band gobhi", "bandh gobhi", "पत्ता गोभी", "बंद गोभी", "ਬੰਦ ਗੋਭੀ"]),
    "Paddy": ("paddy", "धान", "ਝੋਨਾ", ["paddy", "dhaan", "dhan", "jhona", "jhone", "धान", "ਝੋਨਾ", "ਝੋਨੇ"]),
    "Rice": ("rice", "चावल", "ਚੌਲ", ["rice", "chawal", "chaawal", "basmati", "चावल", "ਚੌਲ"]),
    "Garlic": ("garlic", "लहसुन", "ਲਸਣ", ["garlic", "lahsun", "lehsun", "लहसुन", "ਲਸਣ"]),
    "Ginger": ("ginger", "अदरक", "ਅਦਰਕ", ["ginger", "adrak", "अदरक", "ਅਦਰਕ"]),
    "Green Chilli": ("chil", "हरी मिर्च", "ਹਰੀ ਮਿਰਚ", ["chilli", "chili", "mirch", "मिर्च", "ਮਿਰਚ"]),
    "Peas": ("pea", "मटर", "ਮਟਰ", ["peas", "matar", "mattar", "मटर", "ਮਟਰ"]),
    "Carrot": ("carrot", "गाजर", "ਗਾਜਰ", ["carrot", "gajar", "गाजर", "ਗਾਜਰ"]),
    "Radish": ("raddish", "मूली", "ਮੂਲੀ", ["radish", "raddish", "mooli", "muli", "मूली", "ਮੂਲੀ"]),
    "Spinach": ("spinach", "पालक", "ਪਾਲਕ", ["spinach", "palak", "पालक", "ਪਾਲਕ"]),
    "Brinjal": ("brinjal", "बैंगन", "ਬੈਂਗਣ", ["brinjal", "baingan", "bengan", "बैंगन", "ਬੈਂਗਣ"]),
    "Okra": ("bhindi", "भिंडी", "ਭਿੰਡੀ", ["okra", "bhindi", "ladies finger", "भिंडी", "ਭਿੰਡੀ"]),
    "Capsicum": ("capsicum", "शिमला मिर्च", "ਸ਼ਿਮਲਾ ਮਿਰਚ", ["capsicum", "shimla mirch", "शिमला मिर्च", "ਸ਼ਿਮਲਾ ਮਿਰਚ"]),
    "Bottle Gourd": ("bottle gourd", "लौकी", "ਘੀਆ", ["bottle gourd", "lauki", "ghiya", "लौकी", "ਘੀਆ"]),
    "Cucumber": ("cucumbar", "खीरा", "ਖੀਰਾ", ["cucumber", "kheera", "khira", "खीरा", "ਖੀਰਾ"]),
    "Pumpkin": ("pumpkin", "कद्दू", "ਕੱਦੂ", ["pumpkin", "kaddu", "कद्दू", "ਕੱਦੂ"]),
    "Lemon": ("lemon", "नींबू", "ਨਿੰਬੂ", ["lemon", "nimbu", "neembu", "नींबू", "ਨਿੰਬੂ"]),
    "Coriander": ("coriander", "धनिया", "ਧਨੀਆ", ["coriander", "dhaniya", "dhania", "धनिया", "ਧਨੀਆ"]),
    "Methi": ("methi", "मेथी", "ਮੇਥੀ", ["methi", "fenugreek", "मेथी", "ਮੇਥੀ"]),
    "Maize": ("maize", "मक्का", "ਮੱਕੀ", ["maize", "corn", "makka", "makki", "मक्का", "ਮੱਕੀ"]),
    "Mustard": ("mustard", "सरसों", "ਸਰ੍ਹੋਂ", ["mustard", "sarson", "सरसों", "ਸਰ੍ਹੋਂ"]),
    "Cotton": ("cotton", "कपास", "ਨਰਮਾ", ["cotton", "kapas", "narma", "कपास", "ਕਪਾਹ", "ਨਰਮਾ"]),
    "Gram": ("gram", "चना", "ਛੋਲੇ", ["chana", "chhole", "चना", "ਛੋਲੇ"]),
    "Apple": ("apple", "सेब", "ਸੇਬ", ["apple", "seb", "सेब", "ਸੇਬ"]),
    "Banana": ("banana", "केला", "ਕੇਲਾ", ["banana", "kela", "केला", "ਕੇਲਾ"]),
    "Kinnow": ("kinnow", "किन्नू", "ਕਿੰਨੂ", ["kinnow", "kinnu", "किन्नू", "ਕਿੰਨੂ"]),
    "Guava": ("guava", "अमरूद", "ਅਮਰੂਦ", ["guava", "amrood", "amrud", "अमरूद", "ਅਮਰੂਦ"]),
}
_OUR_WORDS = None


def _norm(text) -> str:
    return re.sub(r"\s+", " ", str(text or "").lower()).strip()


def _has(text: str, word: str) -> bool:
    if word.isascii():
        return re.search(rf"(?<![a-z]){re.escape(word)}(?![a-z])", text) is not None
    return word in text


def find_commodity(text: str) -> str | None:
    """The first non-core commodity named in the text (our 4 crops are not returned), else None."""
    t = _norm(text)
    best = None
    for key, (_, _, _, words) in COMMODITIES.items():
        for w in words:
            if _has(t, w.lower()):
                pos = t.find(w.lower())
                # "patta gobhi" (cabbage) must beat "gobhi" (cauliflower): longest word wins, then earliest
                cand = (-len(w), pos, key)
                if best is None or cand < best:
                    best = cand
    return best[2] if best else None


def local_commodity(name: str, lang: str) -> str:
    """Display name of a commodity (ours via chat_scope.local_name, others from COMMODITIES)."""
    if name in nm.CROPS:
        from chat_scope import local_name
        return local_name(name, lang)
    entry = COMMODITIES.get(name)
    if entry and lang in ("hi", "pa"):
        return entry[1] if lang == "hi" else entry[2]
    return _clean(name)


def _clean(agmark_name: str) -> str:
    """'Pea Pod/Pea Cod/हरी मटर' -> 'Pea Pod'; 'Bhindi(Ladies Finger)' stays."""
    return str(agmark_name or "").split("/")[0].strip()


def _canon(crop: str):
    """(kind, name): ('ours', 'Onion') / ('other', 'Cauliflower') / ('raw', 'whatever was asked')."""
    s = str(crop or "").strip()
    if not s:
        return None, None
    if s.title() in nm.CROPS:
        return "ours", s.title()
    from chat_scope import canonical_crop
    c = canonical_crop(s)
    if c:
        return "ours", c
    for key in COMMODITIES:
        if key.lower() == s.lower():
            return "other", key
    k = find_commodity(s)
    if k:
        return "other", k
    return "raw", s


def _matches(agmark_name: str, kind: str, name: str) -> bool:
    low = str(agmark_name or "").lower()
    if kind == "other":
        test = COMMODITIES[name][0]
        if name == "Rice":                       # "Paddy(Dhan)(Common)" is not rice, "Rice" is
            return low.startswith("rice")
        return test in low
    return name.lower() in low


def _mandi(mandi: str | None) -> str | None:
    s = str(mandi or nm.DEFAULT_BUY_MANDI).strip()
    if s.title() in mo.MANDI_DISTRICTS:
        return s.title()
    from chat_scope import canonical_mandi
    return canonical_mandi(s, list(mo.MANDI_DISTRICTS))


def _live_rows(mandi: str) -> tuple[list, bool]:
    """(today's live rows of the mandi's district, api_ok) - the same cached call as the overview."""
    import live_prices
    state, district = mo.MANDI_DISTRICTS[mandi]
    try:
        live = live_prices.get_live_district_rows(state, [district])
    except Exception as e:
        logging.warning(f"[market_tools] live rows failed: {e}")
        return [], False
    rows = []
    for r in live.get("rows") or []:
        d = mo._iso(r.get("arrival_date"))
        if d:
            rows.append({**r, "date": d})
    return rows, bool(live.get("api_ok"))


# ── 2. get_price ─────────────────────────────────────────────────────────────
def tool_get_price(crop: str, mandi: str = None) -> dict:
    """Today's price of any commodity reported in the mandi's district, each with market, date, source."""
    kind, name = _canon(crop)
    m = _mandi(mandi)
    if not name:
        return {"error": "Please name a crop or vegetable."}
    if m is None:
        return {"error": f"Mandi '{mandi}' is not supported. Supported: {list(mo.MANDI_DISTRICTS)}"}
    state, district = mo.MANDI_DISTRICTS[m]
    today = nm._today()
    out = {"crop": name, "mandi": m, "district": district, "state": state, "as_of": today.isoformat(),
           "core_crop": kind == "ours", "forecast_available": kind == "ours"}
    if kind == "ours":
        ov = mo.tool_get_mandi_overview(m)
        rows = [o for o in (ov.get("our_crops") or []) if o.get("crop") == name] if "error" not in ov else []
        out["prices"] = [{"market": o["market"], "price_rs_qtl": o["price_rs_qtl"],
                          "min_rs_qtl": o.get("min_rs_qtl"), "max_rs_qtl": o.get("max_rs_qtl"),
                          "date": o["date"], "days_old": o.get("days_old"), "source": o["source"],
                          "source_label": o.get("source_label")} for o in rows]
        out["available"] = bool(rows)
        out["live_today"] = any(o["source"] == "live" for o in rows)
        if name == "Wheat":
            out["msp"] = {"msp_rs_qtl": nm.WHEAT_MSP_RS_QTL, "season": nm.WHEAT_MSP_SEASON,
                          "source": nm.WHEAT_MSP_SOURCE}
        out["note"] = ("Forecasts (get_price_forecast) and selling advice are available for this crop."
                       if rows else f"No price on record for {name} in {district} district.")
        out["source"] = ov.get("source") if isinstance(ov, dict) else LIVE_SOURCE
        return out
    rows, api_ok = _live_rows(m)
    mine = [r for r in rows if _matches(r["commodity"], kind, name)]
    if mine:
        latest = max(r["date"] for r in mine)
        mine = sorted((r for r in mine if r["date"] == latest), key=lambda r: r["modal_price_rs_qtl"], reverse=True)
    out["commodity"] = _clean(mine[0]["commodity"]) if mine else name
    out["prices"] = [{"market": r["market"], "price_rs_qtl": r["modal_price_rs_qtl"], "min_rs_qtl": r["min_price_rs_qtl"],
                      "max_rs_qtl": r["max_price_rs_qtl"], "variety": r.get("variety"), "date": r["date"],
                      "days_old": (today - date.fromisoformat(r["date"])).days, "source": "live",
                      "source_label": LIVE_SOURCE} for r in mine[:5]]
    out["available"] = bool(mine)
    out["live_today"] = bool(mine)
    out["api_ok"] = api_ok
    out["reported_today"] = sorted({_clean(r["commodity"]) for r in rows})[:30]
    out["note"] = ("Only today's live price is available for this commodity. Forecasts, price trends and "
                   f"selling advice cover only our 4 crops: {', '.join(nm.CROPS)}.")
    out["source"] = LIVE_SOURCE
    return out


# ── 3. compare_mandis ────────────────────────────────────────────────────────
def _nearby_mandis(origin: str) -> list:
    others = [(m, nm._config_km(origin, m)) for m in mo.MANDI_DISTRICTS if m != origin]
    others = sorted((x for x in others if x[1] is not None), key=lambda x: x[1])
    return [origin] + [m for m, _ in others[:NEARBY_COUNT - 1]]


def tool_compare_mandis(crop: str, mandis=None, origin_mandi: str = None) -> dict:
    """Price, date, source and distance (from origin_mandi) of one crop in 2+ mandis or 'nearby'."""
    kind, name = _canon(crop)
    if not name:
        return {"error": "Please name a crop or vegetable."}
    origin = _mandi(origin_mandi) or nm.DEFAULT_BUY_MANDI
    nearby = mandis is None or (isinstance(mandis, str) and _norm(mandis) in ("nearby", "near", "all", ""))
    if nearby:
        names = _nearby_mandis(origin)
    else:
        raw = mandis if isinstance(mandis, (list, tuple)) else re.split(r"[,/|]| and | vs ", str(mandis))
        names = []
        for x in raw:
            m = _mandi(x) if str(x).strip() else None
            if m and m not in names:
                names.append(m)
        if len(names) < 2:
            return {"error": "Name at least 2 of our mandis, or 'nearby'. Supported: " + ", ".join(mo.MANDI_DISTRICTS)}
    rows = []
    for m in names:
        p = tool_get_price(name, m)
        km = 0 if m == origin else nm._config_km(origin, m)
        best = (p.get("prices") or [None])[0]
        rows.append({"mandi": m, "district": mo.MANDI_DISTRICTS[m][1], "distance_km": km,
                     "market": best["market"] if best else None,
                     "price_rs_qtl": best["price_rs_qtl"] if best else None,
                     "date": best["date"] if best else None,
                     "days_old": best.get("days_old") if best else None,
                     "source": best["source"] if best else None,
                     "source_label": best.get("source_label") if best else None,
                     "highest": False})
    priced = [r for r in rows if r["price_rs_qtl"] is not None]
    fresh = [r for r in priced if r["source"] == "live"] or [r for r in priced if (r["days_old"] or 0) <= FRESH_DAYS]
    pool = fresh or priced
    top = max(pool, key=lambda r: r["price_rs_qtl"], default=None)
    if top:
        top["highest"] = True
    low = min(pool, key=lambda r: r["price_rs_qtl"], default=None)
    return {"crop": name, "core_crop": kind == "ours", "origin_mandi": origin, "nearby": nearby, "rows": rows,
            "highest": {k: top[k] for k in ("mandi", "market", "price_rs_qtl", "date", "source", "distance_km")} if top else None,
            "spread_rs_qtl": round(top["price_rs_qtl"] - low["price_rs_qtl"], 2) if top and low and top is not low else 0,
            "compared_on": "live prices only" if pool and all(r["source"] == "live" for r in pool) else
            "live where reported today, else the last reported price (see each row's date)",
            "distance_note": "road km estimate from origin_mandi (config.py distances)",
            "source": "Agmarknet (data.gov.in): live today, else last reported", "as_of": nm._today().isoformat()}


# ── 5. mandi_info ────────────────────────────────────────────────────────────
def tool_get_mandi_info(mandi: str = None) -> dict:
    """Markets of the mandi's district from real_history_markets.csv; timings/holidays are not in the data."""
    m = _mandi(mandi)
    if m is None:
        return {"error": f"Mandi '{mandi}' is not supported. Supported: {list(mo.MANDI_DISTRICTS)}"}
    state, district = mo.MANDI_DISTRICTS[m]
    hist = nm._history() or {}
    markets = {}
    for (crop, mm), rows in hist.items():
        if mm != m:
            continue
        for r in rows:
            k = nm._norm_market(r["market"])
            e = markets.setdefault(k, {"market": r["market"], "district": r["district"] or district,
                                       "crops": set(), "last_date": r["date"], "days_traded": 0})
            e["crops"].add(crop)
            e["days_traded"] += 1
            if r["date"] >= e["last_date"]:
                e["last_date"] = r["date"]
                if len(r["market"]) > len(e["market"]):  # 'Rayya APMC' over 'Rayya'
                    e["market"] = r["market"]
    today = nm._today()
    out = sorted(markets.values(), key=lambda e: (-e["days_traded"], e["market"]))
    items = [{"market": e["market"], "district": e["district"], "crops": sorted(e["crops"]),
              "last_trade_date": e["last_date"].isoformat(), "days_since_last_trade": (today - e["last_date"]).days,
              "days_with_prices": e["days_traded"]} for e in out]
    return {"mandi": m, "district": district, "state": state, "markets": items, "market_count": len(items),
            "timings_available": False, "holidays_available": False, "phone_available": False,
            "note": ("Opening hours, holidays and phone numbers are not in our data (Agmarknet gives prices only). "
                     "Ask the local market committee (mandi office) or Kisan Call Centre 1800-180-1551 (free)."),
            "source": HISTORY_SOURCE, "as_of": today.isoformat()}
