"""
mandi_overview.py
=================
"Which crops are available at Amritsar mandi? Name them with price" /
"अमृतसर मंडी में कौन कौन सी फसल बिक रही है?" / "aaj ke rates" / "ਕਿਹੜੀਆਂ ਫ਼ਸਲਾਂ" / "which crop is costly?"

These questions name no single crop, so they must never get the "Which crop do you want to sell?"
menu. `tool_get_mandi_overview(mandi)` (LLM tool get_mandi_overview) answers them with every price we
have for one mandi, each with its date and source:

  a) Live: the latest Agmarknet rows for ALL commodities reported in the mandi's district
     (live_prices.get_live_district_rows: ONE call filtered by state + district, no commodity filter,
     cached 30 min). Our 4 crops (config.py) first, then the other commodities reported.
  b) Our crops with no live row: the last real price from data/processed/real_history_markets.csv
     (best-paying market on its latest day), else data/processed/real_history.csv, marked
     "last reported" with its date.
  c) Wheat: the MSP reference (nearest_mandi.WHEAT_MSP_*, RMS 2026-27).

`build_reply` is the offline answer; chat_cards builds the "overview" card from the tool JSON.
Every number shown comes from the tool result. data/ is read-only.
"""

import csv
import logging
from datetime import date, datetime
from pathlib import Path

import nearest_mandi as nm

BASE_DIR = Path(__file__).resolve().parent
REAL_HISTORY_PATH = BASE_DIR / "data" / "processed" / "real_history.csv"   # read-only

# config.py mandi -> (Agmarknet state, Agmarknet district) for the one live call.
MANDI_DISTRICTS = {
    "Amritsar": ("Punjab", "Amritsar"),
    "Jalandhar": ("Punjab", "Jalandhar"),
    "Ludhiana": ("Punjab", "Ludhiana"),
    "Phagwara": ("Punjab", "Kapurthala"),     # Phagwara APMC is in Kapurthala district
    "Delhi": ("NCT of Delhi", "Delhi"),
    "Chandigarh": ("Chandigarh", "Chandigarh"),
    "Jaipur": ("Rajasthan", "Jaipur"),
}
MAX_MARKETS_PER_CROP = 3     # our crops: up to 3 markets each, best price first
MAX_OTHERS = 25              # other commodities in the tool JSON (the LLM reads all of it)
MAX_OTHERS_TEXT = 12         # ...and in the offline reply text
CROP_ICONS = {"Potato": "🥔", "Onion": "🧅", "Tomato": "🍅", "Wheat": "🌾"}


def _iso(ddmmyyyy: str) -> str | None:
    try:
        return datetime.strptime(str(ddmmyyyy).strip(), "%d/%m/%Y").date().isoformat()
    except ValueError:
        return None


# ── b) last reported real price for one of our crops ─────────────────────────
_rh = {"key": None, "data": None}


def _real_history_latest(crop: str, mandi: str):
    """Latest row of data/processed/real_history.csv for (crop, mandi), or None."""
    try:
        st = REAL_HISTORY_PATH.stat()
    except OSError:
        return None
    key = (str(REAL_HISTORY_PATH), st.st_mtime, st.st_size)
    if _rh["key"] != key:
        data = {}
        try:
            with open(REAL_HISTORY_PATH, encoding="utf-8", newline="") as f:
                for r in csv.DictReader(f):
                    try:
                        d = datetime.strptime(r["date"][:10], "%Y-%m-%d").date()
                        price = float(r["price"])
                    except (KeyError, ValueError, TypeError):
                        continue
                    k = (r.get("crop", "").strip(), r.get("mandi", "").strip())
                    if price > 0 and (k not in data or d >= data[k]["date"]):
                        market = (r.get("markets") or "").split("|")[0].strip() or k[1]
                        data[k] = {"date": d, "price": price, "market": market}
        except OSError as e:
            logging.warning(f"[mandi_overview] real_history.csv unreadable: {e}")
            return None
        _rh.update(key=key, data=data)
    return (_rh["data"] or {}).get((crop, mandi))


def _last_reported(crop: str, mandi: str, today: date) -> dict | None:
    r = nm._latest(crop, mandi)
    src = "real_history_markets.csv"
    if r is None:
        r = _real_history_latest(crop, mandi)
        src = "real_history.csv"
    if r is None:
        return None
    return {"crop": crop, "commodity": crop, "market": r["market"], "price_rs_qtl": float(r["price"]),
            "date": r["date"].isoformat(), "days_old": (today - r["date"]).days,
            "source": "last_reported", "source_label": f"Agmarknet history ({src})"}


# ── The tool ─────────────────────────────────────────────────────────────────
def tool_get_mandi_overview(mandi: str = None) -> dict:
    """
    Every crop price we have for one mandi: latest live Agmarknet rows for all commodities in its
    district (our crops first), last reported real price for our crops with no live row, wheat MSP.
    """
    mandi = (mandi or nm.DEFAULT_BUY_MANDI).strip().title()
    if mandi not in MANDI_DISTRICTS:
        return {"error": f"Mandi '{mandi}' is not supported. Supported: {list(MANDI_DISTRICTS)}"}
    state, district = MANDI_DISTRICTS[mandi]
    today = nm._today()
    try:
        import live_prices
        live = live_prices.get_live_district_rows(state, [district])
    except Exception as e:  # the overview still answers from history
        logging.warning(f"[mandi_overview] live rows failed: {e}")
        live = {"rows": [], "api_ok": False, "failed": [district], "arrival_date": None}

    rows = []
    for r in live.get("rows") or []:
        d = _iso(r.get("arrival_date"))
        if d:
            rows.append({**r, "date": d})
    ours = {c.lower(): c for c in nm.CROPS}
    our_crops, missing = [], []
    for crop in nm.CROPS:
        mine = sorted((r for r in rows if r["commodity"].lower() == crop.lower()),
                      key=lambda r: (r["date"], r["modal_price_rs_qtl"]), reverse=True)
        if mine:
            latest = mine[0]["date"]
            mine = sorted((r for r in mine if r["date"] == latest), key=lambda r: r["modal_price_rs_qtl"],
                          reverse=True)[:MAX_MARKETS_PER_CROP]
            for r in mine:
                our_crops.append({
                    "crop": crop, "commodity": r["commodity"], "market": r["market"],
                    "price_rs_qtl": r["modal_price_rs_qtl"], "min_rs_qtl": r["min_price_rs_qtl"],
                    "max_rs_qtl": r["max_price_rs_qtl"], "date": r["date"], "days_old": (today - date.fromisoformat(r["date"])).days,
                    "source": "live", "source_label": "Agmarknet live (data.gov.in)"})
            continue
        last = _last_reported(crop, mandi, today)
        if last:
            our_crops.append(last)
        else:
            missing.append(crop)

    groups = {}
    for r in rows:
        if r["commodity"].lower() in ours:
            continue
        groups.setdefault(r["commodity"], []).append(r)
    others = []
    for name, rs in groups.items():
        latest = max(r["date"] for r in rs)
        rs = [r for r in rs if r["date"] == latest]
        prices = [r["modal_price_rs_qtl"] for r in rs]
        top = max(rs, key=lambda r: r["modal_price_rs_qtl"])
        others.append({"commodity": name, "price_rs_qtl": max(prices), "low_rs_qtl": min(prices),
                       "markets": sorted({r["market"] for r in rs}), "market": top["market"], "date": latest})
    others.sort(key=lambda o: o["commodity"].lower())

    live_items = [o for o in our_crops if o["source"] == "live"] + [
        {"crop": o["commodity"], "market": o["market"], "price_rs_qtl": o["price_rs_qtl"], "date": o["date"]}
        for o in others]
    pool = live_items or [o for o in our_crops]
    hi = max(pool, key=lambda o: o["price_rs_qtl"], default=None)
    our_live = [o for o in our_crops if o["source"] == "live"]
    top_crop = max(our_live or our_crops, key=lambda o: o["price_rs_qtl"], default=None)
    out = {
        "mandi": mandi, "state": state, "district": district, "as_of": today.isoformat(),
        "api_ok": bool(live.get("api_ok")),
        "live_date": _iso(live["arrival_date"]) if live.get("arrival_date") else None,
        "our_crops": our_crops,
        "missing_crops": missing,
        "others": others[:MAX_OTHERS],
        "others_total": len(others),
        "highest": ({"crop": hi["crop"], "market": hi["market"], "price_rs_qtl": hi["price_rs_qtl"],
                     "date": hi["date"], "live": bool(live_items)} if hi else None),
        "top_crop": top_crop["crop"] if top_crop else None,
        "msp": {"crop": "Wheat", "msp_rs_qtl": nm.WHEAT_MSP_RS_QTL, "season": nm.WHEAT_MSP_SEASON,
                "source": nm.WHEAT_MSP_SOURCE, "procurement_months": list(nm.WHEAT_PROCUREMENT_MONTHS)},
        "no_msp_crops": [c for c in nm.CROPS if c != "Wheat"],
        "source": "Agmarknet (data.gov.in) daily mandi prices; last reported = Agmarknet history",
    }
    return out


# ── Reply (offline bot) ──────────────────────────────────────────────────────
def _money(v) -> str:
    return nm._money(v)


def _crop_name(name: str, lang: str) -> str:
    from chat_scope import local_name
    return local_name(name, lang)


def msp_text(lang: str) -> str:
    from lang_data import t
    return t(lang, "nf_msp", season=nm.WHEAT_MSP_SEASON, msp=_money(nm.WHEAT_MSP_RS_QTL),
             source=nm.WHEAT_MSP_SOURCE)


def build_reply(res: dict, lang: str, focus: str | None = None) -> str:
    """Offline reply: our crops (live, then last reported), wheat MSP, other crops, source."""
    from chat_scope import local_name
    from lang_data import t
    if "error" in res:
        return t(lang, "generic_err")
    place = local_name(res["mandi"], lang)
    district = local_name(res["district"], lang)
    lines = [t(lang, "ov_head", mandi=place, district=district, state=nm.state_name(res["state"], lang))]
    hi = res.get("highest")
    if focus == "costly" and hi:
        lines.append(t(lang, "ov_highest", crop=_crop_name(hi["crop"], lang), price=_money(hi["price_rs_qtl"]),
                       market=hi["market"], date=nm.fmt_date(hi["date"], lang)))
    live = [o for o in res["our_crops"] if o["source"] == "live"]
    last = [o for o in res["our_crops"] if o["source"] == "last_reported"]
    if live:
        lines.append(t(lang, "ov_live_head", date=nm.fmt_date(res.get("live_date"), lang)))
        for o in live:
            lines.append(t(lang, "ov_line", icon=CROP_ICONS.get(o["crop"], "🌱"), crop=_crop_name(o["crop"], lang),
                           price=_money(o["price_rs_qtl"]), market=o["market"]))
    elif res.get("api_ok"):
        lines.append(t(lang, "ov_live_none", district=district))
    else:
        lines.append(t(lang, "ov_live_down"))
    if last or res.get("missing_crops"):
        lines.append(t(lang, "ov_last_head"))
        for o in last:
            lines.append(t(lang, "ov_last_line", icon=CROP_ICONS.get(o["crop"], "🌱"),
                           crop=_crop_name(o["crop"], lang), price=_money(o["price_rs_qtl"]),
                           date=nm.fmt_date(o["date"], lang), market=o["market"]))
        for c in res.get("missing_crops") or []:
            lines.append(t(lang, "ov_none_line", icon=CROP_ICONS.get(c, "🌱"), crop=_crop_name(c, lang)))
    lines.append(msp_text(lang))
    others = res.get("others") or []
    if others:
        lines.append(t(lang, "ov_others_head", date=nm.fmt_date(max(o["date"] for o in others), lang)))
        for o in others[:MAX_OTHERS_TEXT]:
            if len(o["markets"]) > 1 and o["low_rs_qtl"] != o["price_rs_qtl"]:
                lines.append(t(lang, "ov_other_range", crop=o["commodity"], lo=_money(o["low_rs_qtl"]),
                               hi=_money(o["price_rs_qtl"]), n=len(o["markets"])))
            else:
                lines.append(t(lang, "ov_other_line", crop=o["commodity"], price=_money(o["price_rs_qtl"]),
                               market=o["market"]))
        more = res.get("others_total", len(others)) - min(len(others), MAX_OTHERS_TEXT)
        if more > 0:
            lines.append(t(lang, "ov_more", n=more))
    lines.append(t(lang, "ov_src"))
    return "\n".join(lines)


def summary(res: dict, lang: str) -> str:
    """One spoken sentence for the card's read-aloud button (numbers from the tool result)."""
    from chat_scope import local_name
    from lang_data import t
    items = []
    for o in res.get("our_crops") or []:
        key = "ov_sum_item" if o["source"] == "live" else "ov_sum_last"
        item = t(lang, key, crop=_crop_name(o["crop"], lang), price=_money(o["price_rs_qtl"]),
                 date=nm.fmt_date(o["date"], lang))
        if item not in items:
            items.append(item)
    return t(lang, "ov_summary", mandi=local_name(res["mandi"], lang), items="; ".join(items))


# ── Intent words ─────────────────────────────────────────────────────────────
OVERVIEW_WORDS = [
    # English / Hinglish
    "which crops", "what crops", "which crop", "what crop", "all crops", "all the crops", "crops available",
    "crop list", "what is selling", "what's selling", "whats selling", "what sells", "being sold",
    "all prices", "all rates", "today's prices", "todays prices", "today prices", "prices today",
    "today's rates", "todays rates", "today rates", "rates today", "mandi rates", "mandi prices",
    "market rates", "market prices", "rate list", "price list", "bhav list", "bhaav list", "prices in",
    "rates in", "prices at", "rates at",
    "kaun si fasal", "kaunsi fasal", "kon si fasal", "konsi fasal", "kaun kaun si", "kon kon si",
    "sab fasal", "sabhi fasal", "saari fasal", "sari fasal", "fasalon", "fasalo ", "aaj ke rate", "aaj ke rates", "aaj ka rate list", "aaj ki rates",
    "aaj ke bhav", "aaj ke bhaav", "aaj ke daam", "aaj ke dam", "kya bik raha", "kya bik rha", "kya bikta",
    "kya bik rahi", "kidhar kya bik",
    # Hindi
    "कौन सी फसल", "कौन सी फ़सल", "कौनसी फसल", "कौन कौन सी", "कौन-कौन सी", "कौन-कौन", "सब फसल",
    "सभी फसल", "सारी फसल", "सब फ़सल", "सभी फ़सल", "फसलों", "फ़सलों", "आज के भाव", "आज के रेट", "आज के दाम",
    "क्या बिक", "बिक रही", "बिक रहा", "बिक रहे", "मंडी भाव", "मंडी के भाव",
    # Punjabi
    "ਕਿਹੜੀਆਂ ਫ਼ਸਲਾਂ", "ਕਿਹੜੀਆਂ ਫਸਲਾਂ", "ਕਿਹੜੀ ਫ਼ਸਲ", "ਕਿਹੜੀ ਫਸਲ", "ਸਾਰੀਆਂ ਫ਼ਸਲਾਂ", "ਸਾਰੀਆਂ ਫਸਲਾਂ",
    "ਫ਼ਸਲਾਂ ਦੇ ਭਾਅ", "ਫਸਲਾਂ ਦੇ ਭਾਅ", "ਅੱਜ ਦੇ ਭਾਅ", "ਅੱਜ ਦੇ ਰੇਟ", "ਵਿਕ ਰਹੀ", "ਵਿਕ ਰਿਹਾ", "ਵਿਕ ਰਹੇ",
    "ਮੰਡੀ ਦੇ ਭਾਅ",
]
COSTLY_WORDS = ["costly", "costliest", "expensive", "highest price", "highest rate", "top price", "mehng",
                "mahang", "mehang", "sabse zyada bhav", "sabse jyada bhav", "sabse zyada rate", "महंग", "महँग",
                "सबसे ज़्यादा भाव", "सबसे ज्यादा भाव", "ਮਹਿੰਗ", "ਸਭ ਤੋਂ ਵੱਧ ਭਾਅ", "ਸਭ ਤੋਂ ਜ਼ਿਆਦਾ ਭਾਅ"]


def _has(text: str, word: str) -> bool:
    import re
    if word.isascii():
        return re.search(r"(?<![a-z])" + re.escape(word.strip()) + r"(?![a-z])", text) is not None
    return word in text


def asks_overview(message: str) -> bool:
    from chat_scope import normalize_text
    t = normalize_text(message).replace("’", "'")
    return any(_has(t, w) for w in OVERVIEW_WORDS) or asks_costly(message)


def asks_costly(message: str) -> bool:
    from chat_scope import normalize_text
    t = normalize_text(message)
    return any((w in t) if not w.isascii() else _has_prefix(t, w) for w in COSTLY_WORDS)


def _has_prefix(text: str, word: str) -> bool:
    import re
    return re.search(r"(?<![a-z])" + re.escape(word), text) is not None
