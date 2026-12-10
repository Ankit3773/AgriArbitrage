"""
farmer_answers.py
=================
Short, farmer-style answers for every intent of intent_router.py (2026-12-03).

Style: the answer first, in 1-2 lines with the number; then at most 3 short detail lines; then 1-3
tap chips. Same language as the farmer (lang_data.py en / hi / pa), no English jargon in hi / pa.

Every number comes from a tool result (the same tools the LLM uses: mandi overview, live sell options,
recommendations, sell timing, nearby options, price trend, cost info) or a config.py constant; the only
arithmetic is total = per quintal x quantity and price differences.

answer(frame, message, history, lang) -> {"reply", "tools_used", "tool_results", "card_results",
                                         "followups", "intent", "lang", "switch_lang"?, "repeat_ok"?}
"""

import logging

from chat_scope import (
    DEFAULT_BUY_MANDI, SUPPORTED_BUY_MANDIS, SUPPORTED_CROPS, SUPPORTED_SELL_MANDIS, get_data_source, local_name,
)
from lang_data import t

ICONS = {"Potato": "🥔", "Onion": "🧅", "Tomato": "🍅", "Wheat": "🌾"}
MAX_DETAIL = 3


def _money(v) -> str:
    from chat_scope import fmt_inr
    v = float(v)
    return fmt_inr(v, 0 if v == int(v) else 2)


def _signed(v) -> str:
    v = float(v)
    return ("+" if v > 0 else "−" if v < 0 else "±") + _money(abs(v))


def _date(iso, lang) -> str:
    import nearest_mandi
    return nearest_mandi.fmt_date(iso, lang)


class _Run:
    """Collects the tools that ran (for cards, 'Based on' and the LLM rules) for one answer."""

    def __init__(self, lang):
        self.lang = lang
        self.tools, self.results, self.card = [], [], []
        self._ov = {}

    def call(self, name, fn, card=False, **args):
        res = fn(**args)
        self.tools.append(name)
        entry = {"tool": name, "args": args, "result": res}
        self.results.append(entry)
        if card:
            self.card.append(entry)
        return res

    def drop(self, *names):
        """Forget tools that gave nothing usable (they are not what the answer is based on)."""
        self.tools = [n for n in self.tools if n not in names]
        self.results = [x for x in self.results if x["tool"] not in names]
        self.card = [x for x in self.card if x["tool"] not in names]

    def overview(self, mandi, card=False):
        if mandi not in self._ov:
            import mandi_overview
            self._ov[mandi] = self.call("get_mandi_overview", mandi_overview.tool_get_mandi_overview, card=card,
                                        mandi=mandi)
        elif card:
            self.card.append({"tool": "get_mandi_overview", "args": {"mandi": mandi}, "result": self._ov[mandi]})
        return self._ov[mandi]

    def n(self, name):
        return local_name(name, self.lang) if name else ""

    def chip(self, key, **kw):
        s = t(self.lang, key, **kw)
        return {"label": s, "text": s}


def _compose(head, details=(), note=None) -> str:
    lines = [head] + [d for d in details if d][:MAX_DETAIL - (1 if note else 0)]
    if note:
        lines.append(note)
    return "\n".join(l for l in lines if l)


def _qty(q, lang) -> str:
    return t(lang, "qty", q=f"{float(q):g}")


def _label(lang, source=None) -> str:
    return t(lang, "lbl_demo") if (source or get_data_source()) == "synthetic" else ""


def _assumed(f, r) -> str | None:
    return t(r.lang, "assume_origin", origin=r.n(DEFAULT_BUY_MANDI)) if not f.get("origin") else None


# ── Prices ───────────────────────────────────────────────────────────────────
def _crop_rows(ov, crop):
    if not isinstance(ov, dict) or "error" in ov:
        return []
    return [o for o in ov.get("our_crops") or [] if o.get("crop") == crop]


def _today_row(row) -> bool:
    """Live feed row dated today. The feed can still carry yesterday's rows, which must not be called "today"."""
    return row.get("source") == "live" and not row.get("days_old")


def _price_line(r, crop, mandi, row) -> str:
    L = r.lang
    key = "pt_live" if _today_row(row) else "pt_last"
    return t(L, key, icon=ICONS.get(crop, "🌱"), crop=r.n(crop), mandi=r.n(mandi), price=_money(row["price_rs_qtl"]),
             market=row.get("market", ""), date=_date(row.get("date"), L))


def _msp_line(L) -> str:
    import nearest_mandi as nm
    return t(L, "pt_msp", msp=_money(nm.WHEAT_MSP_RS_QTL))


def _stale(crop, mandi) -> bool:
    try:
        import nearest_mandi
        return bool(nearest_mandi.needs_fallback(crop, mandi, nearest_mandi._excluded()))
    except Exception as e:  # pragma: no cover
        logging.warning(f"fallback check skipped: {e}")
        return False


def _forecast_line(r, crop, mandi):
    try:
        from chat_engine import tool_get_price_forecast
        fc = r.call("get_price_forecast", tool_get_price_forecast, card=True, crop=crop, mandi=mandi)
    except Exception:
        return None
    if not isinstance(fc, dict) or "error" in fc or not fc.get("forecast_price_rs_qtl"):
        return None
    return t(r.lang, "pt_fc", days=t(r.lang, "days", n=fc.get("days_ahead", 3)),
             price=_money(fc["forecast_price_rs_qtl"]), label=_label(r.lang))


def price_today(f, r, message, history):
    L, crop, mandi = r.lang, f["crop"], f.get("place") or (f.get("origin") if f.get("src", {}).get("origin") else None)
    if f.get("time") in ("tomorrow", "future") and mandi:
        from chat_engine import tool_get_price_forecast
        if _stale(crop, mandi):  # excluded series: never the model's number
            return nearby(f, r, history, center=mandi)
        fc = r.call("get_price_forecast", tool_get_price_forecast, card=True, crop=crop, mandi=mandi)
        rows = _crop_rows(r.overview(mandi), crop)
        today = _price_line(r, crop, mandi, rows[0]) if rows else None
        if "error" not in fc and fc.get("forecast_price_rs_qtl"):
            head = t(L, "pt_tomorrow", crop=r.n(crop), mandi=r.n(mandi), price=_money(fc["forecast_price_rs_qtl"]),
                     days=t(L, "days", n=fc.get("days_ahead", 3)), label=_label(L))
            return _compose(head, [today])
        if today:
            return _compose(t(L, "pt_no_forecast", crop=r.n(crop), mandi=r.n(mandi)), [today])
    if mandi:
        if _stale(crop, mandi):  # excluded series / no recent trade: never a dead end, never the model
            return nearby(f, r, history, center=mandi)
        rows = _crop_rows(r.overview(mandi), crop)
        if not rows:
            return nearby(f, r, history, center=mandi)
        top = rows[0]
        details = []
        if top.get("source") == "live" and top.get("min_rs_qtl") and top.get("min_rs_qtl") != top.get("max_rs_qtl"):
            details.append(t(L, "pt_range", lo=_money(top["min_rs_qtl"]), hi=_money(top["max_rs_qtl"])))
        if len(rows) > 1:
            details.append(t(L, "pt_more", items=", ".join(f"{o['market']} {_money(o['price_rs_qtl'])}"
                                                           for o in rows[1:3])))
        if top.get("source") != "live":  # no trade today: add the model's estimate (and its card)
            fl = _forecast_line(r, crop, mandi)
            if fl:
                details.insert(0, fl)
        if crop == "Wheat":
            details.append(_msp_line(L))
        return _compose(_price_line(r, crop, mandi, top), details)
    # no mandi named or known: today's price in every Punjab mandi, highest first
    best = []
    for m in SUPPORTED_BUY_MANDIS:
        rows = _crop_rows(r.overview(m), crop)
        if rows:
            best.append((m, rows[0]))
    if not best:
        return nearby(f, r, history, center=DEFAULT_BUY_MANDI)
    live = [b for b in best if b[1].get("source") == "live"]
    pool = live or best
    m0, row0 = max(pool, key=lambda b: b[1]["price_rs_qtl"])
    if _today_row(row0):
        head = t(L, "pt_multi_head", icon=ICONS.get(crop, "🌱"), crop=r.n(crop), price=_money(row0["price_rs_qtl"]),
                 mandi=r.n(m0), market=row0.get("market", ""), date=_date(row0.get("date"), L))
    else:
        head = _price_line(r, crop, m0, row0)
    details = [t(L, "pt_multi_line", mandi=r.n(m), price=_money(o["price_rs_qtl"]), market=o.get("market", ""),
                 date=_date(o.get("date"), L)) for m, o in best if m != m0]
    if crop == "Wheat":
        details = details[:2] + [_msp_line(L)]
    return _compose(head, details)


def mandi_overview(f, r, message, history):
    L = r.lang
    mandi = f.get("place") or f.get("origin") or DEFAULT_BUY_MANDI
    ov = r.overview(mandi, card=True)
    if not isinstance(ov, dict) or "error" in ov:
        return t(L, "ov2_none", mandi=r.n(mandi))
    ours = ov.get("our_crops") or []
    if f.get("sub") == "costly" and ov.get("highest"):
        h = ov["highest"]
        crop_name = r.n(h["crop"]) if h["crop"] in SUPPORTED_CROPS else h["crop"]
        head = t(L, "ov2_costly", crop=crop_name, price=_money(h["price_rs_qtl"]), market=h.get("market", ""),
                 date=_date(h.get("date"), L))
    else:
        dates = [o["date"] for o in ours if o.get("source") == "live"] or [ov.get("as_of")]
        head = t(L, "ov2_head", mandi=r.n(mandi), date=_date(max(d for d in dates if d), L))
    seen, items = set(), []
    for o in ours:
        if o["crop"] in seen:
            continue
        seen.add(o["crop"])
        key = "ov2_item" if o.get("source") == "live" else "ov2_item_last"
        items.append(t(L, key, icon=ICONS.get(o["crop"], "🌱"), crop=r.n(o["crop"]), price=_money(o["price_rs_qtl"]),
                       date=_date(o.get("date"), L)))
    details = [" · ".join(items)] if items else [t(L, "ov2_none", mandi=r.n(mandi))]
    if not any(o["crop"] == "Wheat" and o.get("source") == "live" for o in ours):
        details.append(_msp_line(L))
    others = ov.get("others") or []
    if others:
        more = ov.get("others_total", len(others)) - 4
        details.append(t(L, "ov2_others", items=", ".join(f"{o['commodity']} {_money(o['price_rs_qtl'])}"
                                                          for o in others[:4]),
                         more=t(L, "ov2_more", n=more) if more > 0 else ""))
    return _compose(head, details)


def _cmp_km(r, row, origin):
    km = row.get("distance_km")
    return t(r.lang, "cmp_km", km=km, origin=r.n(origin)) if km and origin else ""


def _cmp_date(r, row):
    d = _date(row.get("date"), r.lang)
    return d if row.get("source") == "live" else t(r.lang, "cmp_last", date=d)


def compare_rows(r, res, crop_label, icon, skip_top=True):
    """Head + per-mandi lines from a compare_mandis result (numbers from the tool only)."""
    L, origin = r.lang, res.get("origin_mandi")
    rows = res.get("rows") or []
    top = next((x for x in rows if x.get("highest")), None)
    lines = []
    for x in rows:
        if skip_top and x is top:
            continue
        if x.get("price_rs_qtl") is None:
            lines.append(t(L, "cmp_row_na", mandi=r.n(x["mandi"])))
        else:
            lines.append(t(L, "cmp_row", mandi=r.n(x["mandi"]), price=_money(x["price_rs_qtl"]), market=x.get("market", ""),
                           date=_cmp_date(r, x), km=_cmp_km(r, x, origin)))
    if not top:
        return None, lines
    head = t(L, "cmp_top", icon=icon, crop=crop_label, price=_money(top["price_rs_qtl"]), mandi=r.n(top["mandi"]),
             market=top.get("market", ""), date=_cmp_date(r, top), km=_cmp_km(r, top, origin))
    return head, lines


def compare(f, r, message, history):
    import market_tools
    L = r.lang
    mandis = list(dict.fromkeys(f.get("mandis") or []))
    origin = f.get("origin") or (mandis[0] if mandis else None) or f.get("place") or DEFAULT_BUY_MANDI
    crop = f.get("crop") if f.get("src", {}).get("crop") == "message" or f.get("followup") or f.get("sub") else None
    sub = f.get("sub")
    if crop and (sub in ("nearby", "all") or len(mandis) < 2):
        which = list(market_tools.mo.MANDI_DISTRICTS) if sub == "all" else "nearby"
        if sub == "nearby" and f.get("place"):
            origin = f["place"]
        res = r.call("compare_mandis", market_tools.tool_compare_mandis, card=True, crop=crop, mandis=which,
                     origin_mandi=origin)
        head, lines = compare_rows(r, res, r.n(crop), ICONS.get(crop, "🌱"))
        if not head:
            return t(L, "cmp_none", crop=r.n(crop), mandis=", ".join(r.n(x["mandi"]) for x in res.get("rows") or []))
        return _compose(head, lines)
    if len(mandis) < 2:
        base = f.get("place") or f.get("origin") or DEFAULT_BUY_MANDI
        other = "Ludhiana" if base != "Ludhiana" else "Jalandhar"
        mandis = [base, other]
    a, b = mandis[:2]
    if crop:
        res = r.call("compare_mandis", market_tools.tool_compare_mandis, card=True, crop=crop, mandis=mandis,
                     origin_mandi=f.get("origin") or DEFAULT_BUY_MANDI)
        rows = {x["mandi"]: x for x in res.get("rows") or []}
        ra, rb = rows.get(a), rows.get(b)
        if ra and rb and ra.get("price_rs_qtl") is not None and rb.get("price_rs_qtl") is not None:
            hi_r, lo_r = (ra, rb) if ra["price_rs_qtl"] >= rb["price_rs_qtl"] else (rb, ra)
            diff = round(hi_r["price_rs_qtl"] - lo_r["price_rs_qtl"], 2)
            if diff == 0:
                head = t(L, "cmp_same", icon=ICONS[crop], crop=r.n(crop), price=_money(ra["price_rs_qtl"]),
                         a=r.n(a), b=r.n(b))
            else:
                live = all(_today_row(x) for x in (hi_r, lo_r))
                head = t(L, "cmp_crop" if live else "cmp_crop_last", icon=ICONS[crop], crop=r.n(crop), hi_m=r.n(hi_r["mandi"]),
                         hi_p=_money(hi_r["price_rs_qtl"]), lo_m=r.n(lo_r["mandi"]), lo_p=_money(lo_r["price_rs_qtl"]),
                         diff=_money(diff))
            _, lines = compare_rows(r, res, r.n(crop), ICONS[crop], skip_top=False)
            return _compose(head, lines[:len(mandis)])
    ova, ovb = r.overview(a), r.overview(b)
    crops = [crop] if crop else list(SUPPORTED_CROPS)

    def row(ov, c):
        rows = _crop_rows(ov, c)
        return rows[0] if rows else None

    lines = []
    for c in crops:
        ra, rb = row(ova, c), row(ovb, c)
        if not (ra or rb):
            continue

        def cell(x):
            return f"{_money(x['price_rs_qtl'])} ({_date(x.get('date'), L)})" if x else t(L, "cmp_na")
        lines.append(t(L, "cmp_line", icon=ICONS.get(c, "🌱"), crop=r.n(c), a=r.n(a), b=r.n(b), pa=cell(ra), pb=cell(rb)))
    if not lines:
        return t(L, "ov2_none", mandi=f"{r.n(a)}, {r.n(b)}")
    return _compose(t(L, "cmp_head", a=r.n(a), b=r.n(b)), lines)


# ── Any other commodity (cauliflower, paddy ...): today's live price only ────
def commodity_price(f, r, message, history, commodity):
    """get_price / compare_mandis for a commodity outside our 4 crops; says plainly there is no forecast."""
    import market_tools
    from chat_scope import supported_list_text
    L = r.lang
    name = market_tools.local_commodity(commodity, L)
    note = t(L, "mp_note", crop=name)
    mandis = list(dict.fromkeys(f.get("mandis") or []))
    place = f.get("place") or (mandis[0] if len(mandis) == 1 else None)
    if len(mandis) >= 2 or f.get("intent") == "compare" or not place:
        which = mandis if len(mandis) >= 2 else (
            "nearby" if f.get("sub") == "nearby" else list(SUPPORTED_BUY_MANDIS))
        res = r.call("compare_mandis", market_tools.tool_compare_mandis, card=True, crop=commodity, mandis=which,
                     origin_mandi=f.get("origin") or place or DEFAULT_BUY_MANDI)
        head, lines = compare_rows(r, res, name, "🥬")
        if head:
            priced = [x for x in lines if "₹" in x]
            return _compose(head, priced[:2], note)
        place = place or DEFAULT_BUY_MANDI
    res = r.call("get_price", market_tools.tool_get_price, crop=commodity, mandi=place)
    prices = res.get("prices") or []
    if prices:
        top = prices[0]
        head = t(L, "mp_head" if _today_row(top) else "pt_last", icon="🥬", crop=name, mandi=r.n(place), price=_money(top["price_rs_qtl"]),
                 market=top["market"], date=_date(top["date"], L))
        details = []
        if top.get("min_rs_qtl") and top.get("min_rs_qtl") != top.get("max_rs_qtl"):
            details.append(t(L, "pt_range", lo=_money(top["min_rs_qtl"]), hi=_money(top["max_rs_qtl"])))
        if len(prices) > 1:
            details.append(t(L, "pt_more", items=", ".join(f"{o['market']} {_money(o['price_rs_qtl'])}"
                                                           for o in prices[1:3])))
        return _compose(head, details, note)
    lines = [t(L, "mp_none", crop=name, mandi=r.n(place))]
    if res.get("reported_today"):
        lines.append(t(L, "mp_reported", items=", ".join(res["reported_today"][:6])))
    lines.append(t(L, "mp_full_help") + "\n" + supported_list_text(L))
    return "\n".join(lines)


def _trend_line(r, comp, span_key, now):
    L = r.lang
    if comp.get("from"):  # same week last year: a date range
        d_old = _date(comp["from"], L) if comp["from"] == comp["to"] else (
            f"{_date(comp['from'], L)} – {_date(comp['to'], L)}")
    else:
        d_old = _date(comp["date"], L)
    kw = dict(arrow=comp["arrow"], span=t(L, span_key), diff=_money(abs(comp["change_rs_qtl"])),
              pct=f"{abs(comp['change_pct']):g}", old=_money(comp["price_rs_qtl"]), d_old=d_old)
    if comp["direction"] == "steady":
        return t(L, "tr2_same", d=t(L, "tr2_d_up" if comp["change_rs_qtl"] >= 0 else "tr2_d_down"),
                 **{**kw, "diff": _signed(comp["change_rs_qtl"]), "pct": f"{comp['change_pct']:+g}"})
    return t(L, "tr2_up" if comp["direction"] == "up" else "tr2_down", **kw)


def trend(f, r, message, history):
    import price_trend
    L, crop = r.lang, f["crop"]
    mandi = f.get("place") or f.get("origin") or DEFAULT_BUY_MANDI
    note = None   # the mandi is named in the head line
    res = r.call("get_price_trend", price_trend.tool_get_price_trend, card=True, crop=crop, mandi=mandi)
    icon = ICONS.get(crop, "🌱")
    if "error" in res or not res.get("available"):
        f2 = dict(f, place=mandi, time=None)
        return t(L, "tr_none", crop=r.n(crop), mandi=r.n(mandi)) + "\n" + price_today(f2, r, message, history)
    now = res["latest"]
    head = t(L, "tr2_head", icon=icon, crop=r.n(crop), mandi=r.n(mandi), now=_money(now["price_rs_qtl"]),
             d_now=_date(now["date"], L), arrow=res.get("arrow") or "")
    parts = [("week", "tr2_week"), ("month", "tr2_month"), ("same_week_last_year", "tr2_year")]
    if f.get("time") == "last_month":
        parts = [parts[1], parts[0], parts[2]]
    elif f.get("time") == "last_year":
        parts = [parts[2], parts[0], parts[1]]
    details = [_trend_line(r, res[k], span, now) for k, span in parts if res.get(k)]
    if f.get("time") == "last_year" and not res.get("same_week_last_year"):
        y = res.get("same_day_last_year")
        if y:
            details.insert(0, t(L, "tr_year", date=_date(y["date"], L), price=_money(y["price_rs_qtl"])))
        else:
            from datetime import date, timedelta
            ago = (date.fromisoformat(res.get("as_of") or now["date"]) - timedelta(days=365)).isoformat()
            details.insert(0, t(L, "tr2_no_year", crop=r.n(crop), date=_date(ago, L),
                                why=t(L, "tr2_why_wheat") if crop == "Wheat" else ""))
    if res.get("days_since_latest", 0) > 14:
        details.insert(0, t(L, "tr_old", date=_date(now["date"], L)))
    if crop == "Wheat":
        details = details[:MAX_DETAIL - 1 - (1 if note else 0)] + [_msp_line(L)]
    return _compose(head, details, note)


# ── Selling ──────────────────────────────────────────────────────────────────
def _p(f, intent="where_to_sell"):
    return {"crop": f["crop"], "intent": intent, "origin_mandi": f.get("origin"),
            "quantity_qtl": f.get("quantity_qtl"), "origin_assumed": not f.get("origin")}


def _fallback(f, message):
    try:
        import nearest_mandi
        return nearest_mandi.fallback_center(_p(f), message)
    except Exception as e:  # pragma: no cover
        logging.warning(f"fallback check skipped: {e}")
        return None


def _place(r, o) -> str:
    """'Sahnewal APMC (Ludhiana district)' in the reply language."""
    if o.get("market") and o.get("district"):
        return t(r.lang, "ls_place", market=o["market"], district=r.n(o["district"]))
    return o.get("display_name") or o.get("market") or ""


def _sale_ctx(f, r):
    """crop, quantity (or None), origin and the 'assumed' notes (origin / quantity) for a selling answer."""
    import sale_text
    L, qty = r.lang, f.get("quantity_qtl")
    origin = f.get("origin") or DEFAULT_BUY_MANDI
    notes = [n for n in (_assumed(f, r),
                         None if qty else t(L, "sa_qty_assumed", qty=sale_text.qty_text(10, L))) if n]
    return f["crop"], qty, origin, " ".join(notes) or None


def _rain(r, crop, origin, res=None, sub=None):
    """One warning line for tomato / onion when rain is expected at the origin in the next 3 days."""
    import sale_text
    import weather_alert
    if isinstance(res, dict) and "weather" in res:
        alert = res["weather"]  # sell_advisor already looked
    else:
        try:
            alert = weather_alert.alert_for(crop, origin)
        except Exception:  # pragma: no cover
            alert = None
    if alert:
        return sale_text.weather_line(alert, crop, origin, r.lang)
    if sub == "weather":  # the farmer asked about rain: say what the forecast shows
        try:
            o = weather_alert.rain_outlook(origin)
        except Exception:  # pragma: no cover
            o = None
        if o and o.get("rain_expected"):
            return sale_text.weather_line(o, crop, origin, r.lang)
        return t(r.lang, "sa_rain_clear" if o else "sa_rain_unknown", origin=r.n(origin))
    return ""


def _nearby_wanted(message):
    try:
        import nearest_mandi
        return nearest_mandi.asks_nearby(message)
    except Exception:  # pragma: no cover
        return False


def where_to_sell(f, r, message, history):
    """ONE recommendation: the most money in hand (local market, district markets, nearby mandis), local always shown."""
    import sale_text
    import sell_advisor
    L = r.lang
    crop, qty, origin, note = _sale_ctx(f, r)
    if _nearby_wanted(message):
        return nearby(f, r, history, center=origin)
    res = r.call("get_best_sale", sell_advisor.tool_get_best_sale, card=True, crop=crop, quantity_qtl=qty,
                 origin_mandi=origin)
    lines = sale_text.best_lines(res, L) if isinstance(res, dict) and "error" not in res else {}
    if not lines:  # no recent price anywhere: the pipeline's answer, then the nearby fallback
        r.drop("get_best_sale")
        return _where_to_sell_pipeline(f, r, message, history)
    details = [lines["why"], _rain(r, crop, origin)]
    if crop == "Wheat":
        details.append(_msp_line(L))
    return _compose(lines["head"], details, note)


def earnings(f, r, message, history):
    if len(f.get("prices") or []) >= 2:
        import offline_bot
        p = offline_bot.parse(message, history, r.lang)
        p.update({"crop": f["crop"], "origin_mandi": f.get("origin"), "origin_assumed": not f.get("origin"),
                  "sell_mandi": f.get("target"), "quantity_qtl": f.get("quantity_qtl"), "lang": r.lang})
        p["prices"] = f["prices"]
        return offline_bot._profit(p, r.tools, r.results)
    target = f.get("target")
    if not target or target == (f.get("origin") or DEFAULT_BUY_MANDI):
        return where_to_sell(f, r, message, history)
    import sale_text
    import sell_advisor
    L = r.lang
    crop, qty, origin, note = _sale_ctx(f, r)
    res = r.call("get_best_sale", sell_advisor.tool_get_best_sale, card=True, crop=crop, quantity_qtl=qty,
                 origin_mandi=origin)
    if not isinstance(res, dict) or "error" in res or not res.get("best"):
        r.drop("get_best_sale")
        return _earnings_pipeline(f, r, message, history)
    opt = next((o for o in res.get("options") or [] if o["mandi"] == target and o["kind"] != "local"), None)
    best, loc = res["best"], res.get("local")
    if not opt:
        head = t(L, "sa_target_none", crop=r.n(crop), mandi=r.n(target))
        lines = sale_text.best_lines(res, L)
        return _compose(head, [lines["head"], lines["why"]], note)
    q = sale_text.qty_text(res["quantity_qtl"], L)
    if loc:
        diff = opt["net_total_rs"] - loc["net_total_rs"]
        head = t(L, "sa_target", mandi=r.n(target), total=sale_text.rs(opt["net_total_rs"]),
                 net=sale_text.money(opt["net_rs_qtl"]), qty=q, diff=sale_text.rs(abs(diff)),
                 ml=t(L, "sa_more" if diff >= 0 else "sa_less")) + " " + sale_text.local_line(res, L)
    else:
        head = t(L, "sa_best", place=r.n(target), total=sale_text.rs(opt["net_total_rs"]),
                 net=sale_text.money(opt["net_rs_qtl"]), qty=q).replace("✅", "💰") + " " + sale_text.local_line(res, L)
    why = t(L, "sa_target_why", price=sale_text.money(opt["price_rs_qtl"]), date=_date(opt.get("date"), L),
            km=f"{opt['distance_km']:g}", veh=sale_text.vehicles(opt["vehicle_plan"], L),
            cost=sale_text.money(opt["cost_rs_qtl"]))
    details = [why]
    if best is not opt and best["mandi"] != target:
        details.append(t(L, "sa_target_best", place=sale_text.place(best, L), total=sale_text.rs(best["net_total_rs"])))
    details.append(_rain(r, crop, origin))
    return _compose(head, details, note)


def sell_or_wait(f, r, message, history, extra=None):
    """Sell now or wait N days (3 by default; 'aadha abhi aadha baad mein' = split), with the model's error."""
    import sale_text
    import sell_advisor
    L = r.lang
    crop, qty, origin, note = _sale_ctx(f, r)
    days = sell_advisor.wait_days(message) or (7 if f.get("time") in ("week", "next_week") else 3)
    split = sell_advisor.asks_split(message)
    if split:
        res = r.call("get_split_sale", sell_advisor.tool_get_split_sale, card=True, crop=crop, quantity_qtl=qty,
                     origin_mandi=origin, days=days)
        lines = sale_text.split_lines(res, L) if isinstance(res, dict) and "error" not in res else {}
    else:
        res = r.call("get_sell_or_wait", sell_advisor.tool_get_sell_or_wait, card=True, crop=crop, quantity_qtl=qty,
                     origin_mandi=origin, days=days)
        lines = sale_text.wait_lines(res, L) if isinstance(res, dict) and "error" not in res else {}
    if not lines:  # no recent price in any mandi: the pipeline's sell-timing answer
        r.drop("get_split_sale", "get_sell_or_wait")
        return _sell_or_wait_pipeline(f, r, message, history, extra=extra)
    details = [lines["why"]]
    rain = _rain(r, crop, origin, res if isinstance(res, dict) else None, sub=f.get("sub"))
    if rain:
        details.append(rain)
    if f.get("sub") == "storage":
        details.append(t(L, "sw_storage"))
    details += extra or []
    return _compose(lines["head"], details, note)


def storage(f, r, message, history):
    L = r.lang
    extra = [_msp_line(L)] if f["crop"] == "Wheat" else []
    body = sell_or_wait(dict(f, sub=None), r, message, history, extra=extra)
    return t(L, "st_head", crop=r.n(f["crop"])) + "\n" + body


# ── Fallback: the pipeline answers (used only when no market has a recent price) ──
def _where_to_sell_pipeline(f, r, message, history):
    """Before 2026-12-03 (kept as the fallback when no market has a recent price): live sell options,
    then the pipeline's recommendations, then the nearby fallback."""
    from chat_engine import tool_get_live_sell_options, tool_get_recommendations
    from chat_cards import local_sale
    L, crop, qty = r.lang, f["crop"], f.get("quantity_qtl")
    origin = f.get("origin") or DEFAULT_BUY_MANDI
    note = _assumed(f, r)
    center = _fallback(dict(f, origin=origin), message)
    if center:
        return nearby(f, r, history, center=center)
    live = r.call("get_live_sell_options", tool_get_live_sell_options, card=True, crop=crop, origin_mandi=origin,
                  quantity_qtl=qty or 10)
    if isinstance(live, dict) and live.get("live_available") and live.get("best"):
        b = live["best"]
        total = t(L, "ws_total", amt=_money(b["total_net_rs"]), qty=_qty(qty, L)) if qty else ""
        head = t(L, "ws_live", place=_place(r, b), net=_money(b["net_per_qtl"]), total=total)
        details = [t(L, "ws_live_detail", price=_money(b["live_price_rs_qtl"]), date=live.get("arrival_date", ""),
                     km=b["distance_km"], transport=_money(b["transport_cost"]), fee=_money(b["mandi_fee"]),
                     loading=_money(b["loading_cost"]), spoil=_money(b.get("spoilage_cost", 0)))]
        nxt = (live.get("top3") or [])[1:3]
        if nxt:
            details.append(t(L, "ws_next", items=", ".join(f"{_place(r, o)} {_money(o['net_per_qtl'])}"
                                                           for o in nxt)))
        if live.get("big_gap_mandis"):  # the model-vs-today gap is never hidden
            from chat_scope import gap_key
            items = ", ".join(t(L, "ls_gap_item", mandi=r.n(g["mandi"]), pred=_money(g["predicted_price_rs_qtl"]),
                                live=_money(g["live_price_rs_qtl"]), gap=f"{g['gap_pct']:+g}")
                              for g in live["big_gap_mandis"])
            note = t(L, gap_key(), items=items) if not note else note + "\n" + t(L, gap_key(), items=items)
        return _compose(head, details, note)
    rec = r.call("get_recommendations", tool_get_recommendations, card=True, crop=crop, origin_mandi=origin)
    if not isinstance(rec, dict) or "error" in rec or not rec.get("options"):
        return nearby(f, r, history, center=origin)
    lbl = _label(L)
    local = local_sale(rec)
    if local:
        total = t(L, "ws_total", amt=_money(round(local["price_rs_qtl"] * qty, 2)), qty=_qty(qty, L)) if qty else ""
        trip = local["best_trip"]
        return _compose(t(L, "ws_local", origin=r.n(origin), price=_money(local["price_rs_qtl"]), total=total),
                        [t(L, "ws_local_why", mandi=r.n(trip["sell_at"]), amt=_money(abs(trip["net_profit_per_qtl"])),
                           tl=(t(L, "ws_tl", amt=_money(abs(round(trip["net_profit_per_qtl"] * qty, 2))), qty=_qty(qty, L))
                               if qty else ""), label=lbl)], note)
    best = max(rec["options"], key=lambda o: float(o["net_profit_per_qtl"]))
    total = (t(L, "ws_more_total", amt=_money(round(best["net_profit_per_qtl"] * qty, 2)), qty=_qty(qty, L))
             if qty else "")
    head = t(L, "ws_pred", label=lbl, mandi=r.n(best["sell_at"]), days=t(L, "days", n=best["days_held"]),
             price=_money(best["forecast_price_rs_qtl"]), gain=_money(best["net_profit_per_qtl"]), origin=r.n(origin),
             total=total)
    others = [o for o in rec["options"] if o is not best][:2]
    details = [t(L, "ws_next", items=", ".join(f"{r.n(o['sell_at'])} {_signed(o['net_profit_per_qtl'])}" for o in others))] \
        if others else []
    return _compose(head, details, note)


def _earnings_pipeline(f, r, message, history):
    if len(f.get("prices") or []) >= 2:
        import offline_bot
        p = offline_bot.parse(message, history, r.lang)
        p.update({"crop": f["crop"], "origin_mandi": f.get("origin"), "origin_assumed": not f.get("origin"),
                  "sell_mandi": f.get("target"), "quantity_qtl": f.get("quantity_qtl"), "lang": r.lang})
        p["prices"] = f["prices"]
        return offline_bot._profit(p, r.tools, r.results)
    if not f.get("target"):
        return _where_to_sell_pipeline(f, r, message, history)
    from chat_engine import tool_get_recommendations
    L, crop, qty, target = r.lang, f["crop"], f.get("quantity_qtl"), f["target"]
    origin = f.get("origin") or DEFAULT_BUY_MANDI
    note = _assumed(f, r)
    rec = r.call("get_recommendations", tool_get_recommendations, card=True, crop=crop, origin_mandi=origin)
    opt = next((o for o in (rec or {}).get("options", []) if o.get("sell_at") == target), None) \
        if isinstance(rec, dict) and "error" not in rec else None
    if not opt:
        return _compose(t(L, "er_none", crop=r.n(crop), origin=r.n(origin), mandi=r.n(target)),
                        [cost(dict(f, sub="freight", origin=origin), r, message, history)], note)
    net = float(opt["net_profit_per_qtl"])
    total = t(L, "er_total", amt=_money(abs(round(net * qty, 2))), qty=_qty(qty, L)) if qty else ""
    if net >= 0:
        head = t(L, "er_gain", mandi=r.n(target), amt=_money(net), origin=r.n(origin), total=total)
    else:
        head = t(L, "er_loss", mandi=r.n(target), amt=_money(abs(net)), origin=r.n(origin), total=total,
                 buy=_money(opt["buy_price_rs_qtl"]))
    return _compose(head, [t(L, "er_detail", mandi=r.n(target), price=_money(opt["forecast_price_rs_qtl"]),
                             days=t(L, "days", n=opt["days_held"]), km=opt["distance_km"], label=_label(L))], note)


def _sell_or_wait_pipeline(f, r, message, history, extra=None):
    import sell_timing
    L, crop = r.lang, f["crop"]
    origin = f.get("origin") or DEFAULT_BUY_MANDI
    note = _assumed(f, r)
    res = r.call("get_sell_timing", sell_timing.tool_get_sell_timing, card=True, crop=crop, origin_mandi=origin)
    if isinstance(res, dict) and res.get("rows"):
        from chat_engine import tool_get_recommendations
        r.call("get_recommendations", tool_get_recommendations, card=True, crop=crop, origin_mandi=origin)
    tail = []
    if f.get("sub") == "weather":
        tail.append(t(L, "sw_weather"))
    elif f.get("sub") == "storage":
        tail.append(t(L, "sw_storage"))
    if "error" in res or not res.get("rows"):
        r.card = [c for c in r.card if c["tool"] != "get_sell_timing"]
        body = _where_to_sell_pipeline(f, r, message, history)
        return t(L, "sw_none", crop=r.n(crop), origin=r.n(origin)) + "\n" + body + ("\n" + tail[0] if tail else "")
    lbl = _label(L, res.get("data_source"))
    rows = res["rows"]

    def when(row):
        return t(L, "tm_today") if row["days_ahead"] == 0 else t(L, "tm_in", n=row["days_ahead"])
    if all(float(x["net_profit_per_qtl"]) < 0 for x in rows):
        head = t(L, "sw_local", origin=r.n(origin), label=lbl)
    else:
        best = max(rows, key=lambda x: float(x["net_profit_per_qtl"]))
        head = t(L, "sw_best", when=when(best), mandi=r.n(best["sell_at"]), amt=_money(best["net_profit_per_qtl"]),
                 origin=r.n(origin), label=lbl)
    items = " · ".join(f"{when(x)} {r.n(x['sell_at'])} {_signed(x['net_profit_per_qtl'])}" for x in rows)
    details = [t(L, "sw_rows", origin=r.n(origin), items=items)] + tail + (extra or [])
    return _compose(head, details, note)


def nearby(f, r, history, center=None):
    import nearest_mandi as nm
    L, crop, qty = r.lang, f["crop"], f.get("quantity_qtl")
    center = center or f.get("origin") or f.get("place") or DEFAULT_BUY_MANDI
    res = r.call("get_nearby_options", nm.tool_get_nearby_options, card=True, crop=crop, mandi=center, quantity_qtl=qty)
    if "error" in res:
        return t(L, "nb2_nothing", crop=r.n(crop), place=r.n(center))
    if res.get("nothing"):  # truly nothing: say so once, what we do have, MSP
        return nm.build_reply(res, L, history)
    lines = []
    status = nm.status_line(res, L)
    if status and not nm._said_before(status, history):
        lines.append(status)
    best = res.get("best")
    live = (res.get("live_state") or {}).get("markets") or []
    if best:
        src = (t(L, "src_model") if best["source"] == "model" else
               t(L, "src_live" if best["source"] == "live" else "src_hist", date=_date(best.get("date"), L)))
        total = t(L, "ws_total", amt=_money(best["total_net_rs"]), qty=_qty(qty, L)) if qty and best.get("total_net_rs") is not None else ""
        lines.append(t(L, "nb2_best", mandi=nm.near_label(best, L), km=best["distance_km"],
                       price=_money(best["price_rs_qtl"]), src=src, net=_money(best["net_per_qtl"]), total=total))
    if live:  # today's real price in a nearby market of the same state
        m = live[0]
        km = "" if m.get("distance_km") is None else t(L, "nf_km_approx", km=m["distance_km"])
        lines.append(t(L, "nb2_live", market=m.get("market", ""), district=r.n(m.get("district", "")),
                       price=_money(m.get("price_rs_qtl")), km=km))
    elif best:
        others = [o for o in res.get("nearest") or [] if o is not best and not o.get("is_best")][:2]
        if others:
            lines.append(t(L, "nb2_next", items=", ".join(
                f"{r.n(o['mandi'])} {_money(o['net_per_qtl'])} ({o['distance_km']} {t(L, 'km_u')})" for o in others)))
    if not best and not live and res.get("district_markets"):
        d = res["district_markets"][0]
        lines.append(t(L, "nb2_district", place=r.n(center), market=d["market"], price=_money(d["price_rs_qtl"]),
                       date=_date(d["date"], L)))
    if len(lines) == (1 if status and lines and lines[0] == status else 0):
        lines.append(t(L, "nb2_nothing", crop=r.n(crop), place=r.n(center)))
    m = nm.msp_line(res, L)
    if m:
        lines.append(m)
    return _compose(lines[0], lines[1:])


# ── Costs ────────────────────────────────────────────────────────────────────
def cost(f, r, message, history):
    import cost_info
    L, sub, crop, qty = r.lang, f.get("sub") or "route", f.get("crop"), f.get("quantity_qtl")
    origin = f.get("origin") or DEFAULT_BUY_MANDI
    target = f.get("target") or (f.get("place") if f.get("place") in SUPPORTED_SELL_MANDIS else None)
    note = _assumed(f, r) if sub in ("freight", "route", "vehicle", "distance") else None
    if sub == "distance":
        return _distance(f, r, origin, note)
    info = r.call("get_cost_info", cost_info.tool_get_cost_info, kind=sub, crop=crop, origin_mandi=origin,
                  target_mandi=target, quantity_qtl=qty)
    rate = dict(rate=f"{info['freight_rs_per_qtl_km']:g}", fee=f"{info['mandi_fee_pct']:g}",
                load=f"{info['loading_rs_per_qtl']:g}")
    routes = info.get("routes") or []

    def route_items(with_total):
        return ", ".join(f"{r.n(x['mandi'])} {_money(x['freight_total_rs'] if with_total else x['freight_rs_per_qtl'])}"
                         f" ({x['distance_km']} {t(L, 'km_u')})" for x in routes)
    if sub == "commission":
        return _compose(t(L, "co_commission"), [t(L, "co_commission2", mandi=r.n(origin), **rate)])
    if sub == "fee":
        return _compose(t(L, "co_fee", **rate), [t(L, "co_fee2", **rate)])
    if sub == "loading":
        total = t(L, "ws_total", amt=_money(info["loading_total_rs"]), qty=_qty(qty, L)) if qty else ""
        return _compose(t(L, "co_loading", total=total, **rate))
    if sub == "spoilage":
        pct = info.get("spoilage_pct")
        head = t(L, "co_spoil", icon=ICONS.get(crop, "🌱"), crop=r.n(crop), pct=f"{pct:g}")
        details = []
        if target:
            from chat_engine import tool_get_recommendations
            rec = r.call("get_recommendations", tool_get_recommendations, crop=crop, origin_mandi=origin)
            opt = next((o for o in (rec or {}).get("options", []) if o.get("sell_at") == target), None) \
                if isinstance(rec, dict) and "error" not in rec else None
            if opt:
                details.append(t(L, "co_spoil_rs", mandi=r.n(target), price=_money(opt["forecast_price_rs_qtl"]),
                                 amt=_money(round(opt["forecast_price_rs_qtl"] * pct / 100, 2))))
        return _compose(head, details)
    if sub == "vehicle" or (sub in ("freight", "route") and target and not (sub == "route" and crop)):
        return _transport(f, r, origin, target, qty, note)
    if sub == "route" and crop and target:
        out = _route_cost(f, r, crop, origin, target, qty)
        if out:
            return _compose(out[0], out[1:], note)
    if target:
        return _transport(f, r, origin, target, qty, note)
    return _compose(t(L, "co_freight_list", origin=r.n(origin), items=route_items(False)),
                    [t(L, "co_rate", **rate)], note)


def _distance(f, r, origin, note):
    """Road km origin -> target (or to every other supported mandi), the same km the sale answers use."""
    import cost_model
    L = r.lang
    target = f.get("target") or f.get("place")
    if target == origin and f.get("origin") is None:
        target = None
    rate = cost_model.FREIGHT_PER_QTL_KM
    mandis = list(SUPPORTED_SELL_MANDIS) + [m for m in SUPPORTED_BUY_MANDIS if m not in SUPPORTED_SELL_MANDIS]
    if target in mandis and target != origin:
        res = r.call("get_distance", cost_model.tool_get_distance, from_mandi=origin, to_mandi=target)
        if "error" not in res:
            return _compose(t(L, "co_dist", origin=r.n(origin), mandi=r.n(target), km=res["distance_km"]),
                            [t(L, "co_dist2", per=_money(res["freight_rs_per_qtl"]), rate=f"{rate:g}")], note)
    rows = []
    for m in mandis:
        if m == origin:
            continue
        res = r.call("get_distance", cost_model.tool_get_distance, from_mandi=origin, to_mandi=m)
        if "error" not in res:
            rows.append(f"{r.n(m)} {res['distance_km']} {t(L, 'km_u')}")
    return _compose(t(L, "co_dist_list", origin=r.n(origin), items=", ".join(rows)),
                    [t(L, "co_rate", rate=f"{rate:g}", fee=f"{cost_model.MANDI_FEE_PCT * 100:g}",
                       load=f"{cost_model.LOADING_COST_PER_QTL:g}")], note)


def _transport(f, r, origin, target, qty, note):
    """Vehicle tier, approximate freight, per-quintal cost and the assumptions (cost_model.tool_transport_quote)."""
    import cost_model
    import sale_text
    L = r.lang
    q = qty or 10
    if not qty:
        note = " ".join(x for x in (note, t(L, "sa_qty_assumed", qty=sale_text.qty_text(q, L))) if x)
    if target:
        res = r.call("get_transport_quote", cost_model.tool_transport_quote, quantity_qtl=q, from_mandi=origin,
                     to_mandi=target)
        if "error" not in res:
            lines = sale_text.quote_lines(res, L)
            return _compose(lines["head"], [lines["why"]], note)
    quotes = [r.call("get_transport_quote", cost_model.tool_transport_quote, quantity_qtl=q, from_mandi=origin,
                     to_mandi=m) for m in SUPPORTED_SELL_MANDIS]
    quotes = [x for x in quotes if "error" not in x]
    head = t(L, "tq_vehicle", qty=sale_text.qty_text(q, L), veh=sale_text.vehicles(cost_model.vehicle_plan(q), L))
    items = ", ".join(f"{r.n(x['to_mandi'])} {sale_text.rs(x['freight_total_rs'])} ({sale_text.money(x['freight_rs_qtl'])}/"
                      f"{t(L, 'u')}, {x['distance_km']} {t(L, 'km_u')})" for x in quotes)
    details = [t(L, "tq_list", origin=r.n(origin), items=items)] if quotes else []
    if quotes:
        details.append(sale_text.assume_line(quotes[0], L))
    return _compose(head, details, note)


def _route_cost(f, r, crop, origin, target, qty):
    from chat_engine import tool_calculate_profit, tool_get_recommendations
    L = r.lang
    rec = r.call("get_recommendations", tool_get_recommendations, crop=crop, origin_mandi=origin)
    opt = next((o for o in (rec or {}).get("options", []) if o.get("sell_at") == target), None) \
        if isinstance(rec, dict) and "error" not in rec else None
    if not opt:
        return None
    res = r.call("calculate_profit", tool_calculate_profit, crop=crop, buy_price=opt["buy_price_rs_qtl"],
                 sell_price=opt["forecast_price_rs_qtl"], distance_km=opt["distance_km"], days_held=opt["days_held"],
                 origin_mandi=origin, sell_mandi=target)
    if "error" in res:
        return None
    keys = ("transport_cost", "mandi_fee", "loading_unloading_cost", "shrinkage_loss", "holding_cost")
    per = round(sum(float(res.get(k) or 0) for k in keys), 2)
    total = t(L, "ws_total", amt=_money(round(per * qty, 2)), qty=_qty(qty, L)) if qty else ""
    net = float(res["net_profit_per_qtl"])
    return [t(L, "co_route", crop=r.n(crop), origin=r.n(origin), mandi=r.n(target), cost=_money(per), total=total),
            t(L, "co_route_detail", transport=_money(res["transport_cost"]), fee=_money(res["mandi_fee"]),
              loading=_money(res["loading_unloading_cost"]), spoil=_money(res["shrinkage_loss"]),
              holding=_money(res["holding_cost"])),
            t(L, "co_route_net", amt=_money(abs(net)), ml=t(L, "co_more" if net >= 0 else "co_less"),
              origin=r.n(origin)) + _label(L)]


# ── MSP, mandi info ──────────────────────────────────────────────────────────
def msp(f, r, message, history):
    """MSP only from msp_official.json (msp_data); a crop that is not saved there gets no number."""
    import msp_data
    L, sub = r.lang, f.get("sub") or "rate"
    asked = msp_data.find_msp_crop(message)
    crop = asked or (f.get("crop") if f.get("src", {}).get("crop") == "message" else None)
    res = r.call("get_msp", msp_data.tool_get_msp, crop=crop or "Wheat")
    if crop in ("Potato", "Onion", "Tomato"):
        return t(L, "msp_crop_none", crop=r.n(crop))
    if crop and crop != "Wheat":
        return msp_not_saved(crop, L)
    if not res.get("available"):
        return msp_not_saved("Wheat", L)
    kw = dict(msp=_money(res["msp_rs_qtl"]), season=res.get("season") or "")
    if sub == "procurement":
        return _compose(t(L, "msp_proc", **kw), [t(L, "msp_proc_src")])
    if sub == "where":
        return _compose(t(L, "msp_where", **kw), [t(L, "msp_proc_src")])
    import general_chat
    return general_chat.msp_reply(crop, L)


def msp_not_saved(crop, L) -> str:
    import msp_data
    return _compose(t(L, "msp_not_saved", crop=msp_data.crop_name(crop, L)),
                    [t(L, "msp_not_saved2", kcc=msp_data.kcc_number())])


def mandi_info(f, r, message, history):
    import general_chat
    import mandi_overview as mo
    L, sub = r.lang, f.get("sub") or "nearest"
    mandi = f.get("place") or f.get("origin")
    if sub == "nearest":
        if f.get("crop"):
            return nearby(f, r, history, center=mandi or DEFAULT_BUY_MANDI)
        return general_chat.nearest_no_crop_reply(mandi if mandi in SUPPORTED_BUY_MANDIS + SUPPORTED_SELL_MANDIS
                                                  else DEFAULT_BUY_MANDI, L)
    if sub in ("timing", "phone"):
        honest = t(L, "mi_timing" if sub == "timing" else "mi_phone", mandi=r.n(mandi) if mandi else t(L, "mi_your"))
        import intent_router
        if sub == "timing" and any(w in message.lower() for w in intent_router.MANDI_TIMING[-8:]):
            honest = t(L, "mi2_hours", mandi=r.n(mandi) if mandi else t(L, "mi_your"))   # holidays
        if not mandi:
            return honest
        import market_tools
        res = r.call("get_mandi_info", market_tools.tool_get_mandi_info, mandi=mandi)
        names = [m["market"] for m in (res.get("markets") or [])[:5]] if isinstance(res, dict) else []
        return _compose(honest, [t(L, "mi2_list_tail", items=", ".join(names))] if names else [])
    import market_tools
    mandi = mandi or DEFAULT_BUY_MANDI
    district = mo.MANDI_DISTRICTS.get(mandi, (None, mandi))[1]
    res = r.call("get_mandi_info", market_tools.tool_get_mandi_info, mandi=mandi)
    markets = res.get("markets") or [] if isinstance(res, dict) else []
    hours = t(L, "mi2_hours", mandi=r.n(mandi))
    if not markets:
        return _compose(t(L, "mi_list_none", district=r.n(district)), [], hours)
    items = ", ".join(t(L, "mi2_item", market=m["market"], date=_date(m["last_trade_date"], L)) for m in markets[:6])
    head = t(L, "mi2_head", n=len(markets), district=r.n(district), items=items)
    top = markets[0]
    crops = ", ".join(r.n(c) for c in top["crops"])
    return _compose(head, [t(L, "mi2_crops", market=top["market"], crops=crops)], hours)


# ── Small talk, out of scope, unclear ────────────────────────────────────────
def _examples(r, history):
    import general_chat
    ex = general_chat.examples(r.lang, history)
    return ex, general_chat.chips(ex)


def smalltalk(f, r, message, history, out):
    import general_chat
    L, sub = r.lang, f.get("sub")
    if sub == "lang_switch" and f.get("lang_switch"):
        target = f["lang_switch"]
        out["switch_lang"] = out["lang"] = target
        r.lang = target
        ex = general_chat.examples(target, history)
        out["followups"] = general_chat.chips(ex)
        return t(target, "sm_switched")
    if sub == "repeat":
        last = f.get("last_content") or (f.get("previous") if (f.get("previous") or {}).get("intent") else None)
        if last and last.get("intent") not in ("smalltalk", "out_of_scope", "unclear", None):
            out["repeat_ok"] = True
            again = dict(last, previous=None)
            return _dispatch(again, r, message, history, out)
        ex, out["followups"] = _examples(r, history)
        return t(L, "sm_repeat_none")
    if sub == "confused":
        prev = next((h.get("content") or "" for h in reversed(history or []) if h.get("role") == "assistant"), "")
        first = prev.strip().split("\n")[0] if prev and not general_chat.is_capability_text(prev) else ""
        ex, out["followups"] = _examples(r, history)
        lines = [t(L, "sm_confused")]
        if first and any(ch.isdigit() for ch in first):
            lines.insert(0, t(L, "sm_confused_prev", line=first))
        return "\n".join(lines)
    if sub == "ack":
        ex, out["followups"] = _examples(r, history)
        return t(L, "sm_ack")
    kind = {"greeting": "greeting", "thanks": "thanks", "help": "help_me"}.get(sub, "help_me")
    reply, ex = general_chat.capability_reply(kind, L, history)
    out["followups"] = general_chat.chips(ex)
    return reply


def out_of_scope(f, r, message, history, out):
    """Disease / seed / fertiliser / loan / insurance / scheme: one polite line + Kisan Call Centre + a prices chip."""
    import msp_data
    L, sub = r.lang, f.get("sub") or "politics"
    ex, chips = _examples(r, history)
    if sub in ("politics", "joke", "weather"):
        out["followups"] = chips
        return t(L, f"oos_{sub}")
    mandi = f.get("place") if f.get("place") in SUPPORTED_BUY_MANDIS + SUPPORTED_SELL_MANDIS else \
        (f.get("origin") or DEFAULT_BUY_MANDI)
    first = r.chip("fu_prices_in", mandi=r.n(mandi))
    out["followups"] = [first] + [c for c in chips if c.get("text") != first.get("text")][:2]
    return "\n".join([t(L, "oos_line", topic=t(L, f"oos_t_{sub}")), t(L, "oos_kcc", kcc=msp_data.kcc_number())])


def unclear(f, r, message, history, out):
    import general_chat
    L = r.lang
    if f.get("sub") == "accuracy":
        import offline_bot
        p = {"lang": L}
        out["intent"] = "model_info"
        return offline_bot._model_info(p, r.tools, r.results)
    ex, out["followups"] = _examples(r, history)
    if f.get("crop"):
        body = price_today(dict(f, intent="price_today", time=None), r, message, history)
        return t(L, "un_head") + "\n" + body
    if f.get("place"):
        body = mandi_overview(dict(f, intent="mandi_overview", sub=None), r, message, history)
        return t(L, "un_head") + "\n" + body
    reply, ex = general_chat.capability_reply("general", L, history)
    out["followups"] = general_chat.chips(ex)
    return reply


# ── Several crops, season / best month, money target (2026-12-07) ───────────
def _month(L, m) -> str:
    return t(L, "full_months").split(",")[int(m) - 1]


def multi_crop(f, r, message, history):
    """Every crop named, one short block each, then which to sell first and why. Never drops a crop."""
    import multi_crop as mc
    import sale_text
    L = r.lang
    cq = f.get("crop_qty") or ([(f["crop"], f.get("quantity_qtl"))] if f.get("crop") else [])
    origin = f.get("origin") or DEFAULT_BUY_MANDI
    res = r.call("compare_crops", mc.tool_compare_crops, crops=[{"crop": c, "quantity_qtl": q} for c, q in cq],
                 origin_mandi=origin)
    if not isinstance(res, dict) or "error" in res:
        r.drop("compare_crops")
        return where_to_sell(f, r, message, history)
    lines = []
    for x in res["crops"]:
        b, loc = x["best"], x["local"]
        kw = dict(icon=ICONS.get(x["crop"], "🌱"), crop=r.n(x["crop"]), qty=_qty(x["quantity_qtl"], L))
        if not b:
            lines.append(t(L, "mc_none", **kw))
        elif loc and loc is not b and loc.get("market") != b.get("market"):
            lines.append(t(L, "mc_line", place=sale_text.place(b, L), total=sale_text.rs(b["net_total_rs"]),
                           net=_money(b["net_rs_qtl"]), local=_money(loc["net_rs_qtl"]), **kw))
        else:
            lines.append(t(L, "mc_line_here", place=sale_text.place(b, L), total=sale_text.rs(b["net_total_rs"]),
                           net=_money(b["net_rs_qtl"]), **kw))
    first = next(x for x in res["crops"] if x["crop"] == res["first"])
    other = next(x for x in res["crops"] if x["crop"] == res["compared_with"])
    if res["reason"] == "perishable":
        lines.append(t(L, "mc_first_perish", crop=r.n(first["crop"]), loss=f"{first['storage_loss_pct_per_day']:g}",
                       other=r.n(other["crop"]), oloss=f"{other['storage_loss_pct_per_day']:g}"))
    else:
        lines.append(t(L, "mc_first_gain", crop=r.n(first["crop"]), gain=_money(first["gain_over_local_rs_qtl"]),
                       other=r.n(other["crop"]), ogain=_money(other["gain_over_local_rs_qtl"] or 0)))
    if any(x["crop"] == "Wheat" for x in res["crops"]):
        lines.append(_msp_line(L))
    notes = [n for n in (_assumed(f, r),
                         t(L, "sa_qty_assumed", qty=sale_text.qty_text(10, L))
                         if not all(x["quantity_given"] for x in res["crops"]) else None) if n]
    if notes:
        lines.append(" ".join(notes))
    return "\n".join(lines)


def season(f, r, message, history):
    """Best / worst month from 2023-2026 history; or sell now vs hold until a month (wheat: MSP + storage)."""
    import seasonality
    L, crop = r.lang, f["crop"]
    if f.get("sub") == "hold" and f.get("month"):
        out = _hold(f, r, message, history)
        if out:
            return out
    mandi = f.get("place") if f.get("src", {}).get("place") == "message" else None
    res = r.call("get_seasonality", seasonality.tool_get_seasonality, crop=crop, mandi=mandi)
    if not isinstance(res, dict) or "error" in res:
        r.drop("get_seasonality")
        return trend(dict(f, intent="trend"), r, message, history)
    hi, lo = res["highest"], res["lowest"]
    where = t(L, "se_all") if res["mandi"] == "all" else r.n(res["mandi"])
    lines = [t(L, "se_best", icon=ICONS.get(crop, "🌱"), crop=r.n(crop), hi_m=_month(L, hi["month"]),
               hi_p=_money(hi["avg_rs_qtl"]), lo_m=_month(L, lo["month"]), lo_p=_money(lo["avg_rs_qtl"]))]
    import nearest_mandi as nm
    now_m = nm._today().month
    cur = next((x for x in res["months"] if x["month"] == now_m), None)
    if cur:
        lines.append(t(L, "se_now", m=_month(L, now_m), p=_money(cur["avg_rs_qtl"]), lo=_money(cur["low_year_rs_qtl"]),
                       hi=_money(cur["high_year_rs_qtl"])))
    lines.append(t(L, "se_src", where=where))
    return "\n".join(lines)


def _hold(f, r, message, history):
    import seasonality
    L, crop = r.lang, f["crop"]
    res = r.call("hold_until", seasonality.tool_hold_until, crop=crop, month=f["month"],
                 origin_mandi=f.get("origin") or DEFAULT_BUY_MANDI, quantity_qtl=f.get("quantity_qtl"))
    if not isinstance(res, dict) or "error" in res or res.get("decision") in ("no_data", "no_price_now", None):
        r.drop("hold_until")
        return None
    import sale_text
    m = _month(L, res["month"])
    now = res["now"]
    kw = dict(crop=r.n(crop), m=m, place=sale_text.place(now, L), now=_money(now["net_rs_qtl"]),
              later=_money(res["later_net_rs_qtl"]), gain=_money(abs(res["gain_rs_qtl"])))
    lines = [t(L, "se_hold_wait" if res["decision"] == "hold" else "se_hold_sell", **kw)]
    lo, hi = res.get("season_range_rs_qtl") or [None, None]
    if res.get("later_basis") == "msp":
        lines.append(t(L, "se_hold_msp", m=m, msp=_money(res["msp"]["msp_rs_qtl"]), season=res["msp"]["season"],
                       avg=_money(res["season_avg_rs_qtl"]), lo=_money(lo), hi=_money(hi)))
    elif res.get("season_avg_rs_qtl"):
        lines.append(t(L, "se_hold_avg", m=m, avg=_money(res["season_avg_rs_qtl"]), lo=_money(lo), hi=_money(hi)))
    cost = t(L, "se_hold_cost", days=t(L, "days", n=res["days"]), cost=_money(res["hold_cost_rs_qtl"]),
             holding=_money(res["holding_rs_qtl"]), loss=_money(res["storage_loss_rs_qtl"]),
             pct=f"{res['storage_loss_pct_per_day']:g}")
    import intent_router as ir
    if not seasonality.month_in(message) and ir._any(ir.normalize_text(message), ir.STORAGE_WORDS):
        return "\n".join([cost, lines[0]])    # "storage da kharcha?" after a hold answer: the cost first, short
    lines.append(cost)
    lines.append(t(L, "se_unc_msp") if res.get("later_basis") == "msp" else
                 t(L, "se_unc", worst=_money(res["later_worst_net_rs_qtl"])))
    note = _assumed(f, r)
    if note:
        lines.append(note)
    return "\n".join(lines)


def money_target(f, r, message, history):
    """'Mujhe 2 lakh chahiye': quintals needed = amount / best net in hand per quintal (and locally, wheat at MSP)."""
    import money_target as mt
    import sale_text
    L, crop = r.lang, f["crop"]
    amount = f.get("amount")
    if not amount:
        return where_to_sell(dict(f, intent="where_to_sell"), r, message, history)
    origin = f.get("origin") or DEFAULT_BUY_MANDI
    res = r.call("quantity_for_amount", mt.tool_quantity_for_amount, crop=crop, amount_rs=amount, origin_mandi=origin)
    if not isinstance(res, dict) or "error" in res or not res.get("best"):
        return t(L, "mt_none", crop=r.n(crop), amount=sale_text.rs(amount)) + "\n" + t(L, "of_src")
    b = res["best"]
    lines = [t(L, "mt_head", amount=sale_text.rs(amount), qty=_qty(res["quintals_needed"], L), crop=r.n(crop),
               place=sale_text.place(b, L), net=_money(b["net_rs_qtl"]))]
    if res.get("local"):
        lines.append(t(L, "mt_local", qty=_qty(res["local"]["quintals_needed"], L),
                       place=sale_text.place(res["local"], L), net=_money(res["local"]["net_rs_qtl"])))
    if res.get("msp"):
        lines.append(t(L, "mt_msp", qty=_qty(res["msp"]["quintals_needed"], L), msp=_money(res["msp"]["msp_rs_qtl"])))
    note = _assumed(f, r)
    if note:
        lines.append(note)
    return "\n".join(lines)


# ── Trader's offer and an upset farmer (2026-12-07) ──────────────────────────
def _offer_price(f):
    import offer_check
    return next((p for p in f.get("prices") or [] if offer_check.MIN_OFFER <= p <= offer_check.MAX_OFFER), None)


def offer_check(f, r, message, history):
    """'Vyapari 1800 de raha hai': the offer vs the latest price at that mandi and the most money in hand elsewhere."""
    import offer_check as oc
    import sale_text
    L, crop = r.lang, f["crop"]
    offer = _offer_price(f)
    if offer is None:  # the number got lost on the way: the plain price answer
        return price_today(dict(f, intent="price_today"), r, message, history)
    origin = f.get("origin") or DEFAULT_BUY_MANDI
    mandi = f.get("place") if f.get("place") in SUPPORTED_BUY_MANDIS + SUPPORTED_SELL_MANDIS else origin
    res = r.call("check_offer", oc.tool_check_offer, crop=crop, offer_rs_qtl=offer, mandi=mandi, origin_mandi=origin,
                 quantity_qtl=f.get("quantity_qtl"))
    if not isinstance(res, dict) or "error" in res:
        return price_today(dict(f, intent="price_today"), r, message, history)
    o, c = _money(offer), r.n(crop)
    ref = res.get("reference")
    lines = []
    stale = res.get("at_mandi_stale")
    if not res.get("at_mandi"):
        if stale:
            lines.append(t(L, "of_stale", crop=c, mandi=r.n(mandi), price=_money(stale["price_rs_qtl"]),
                           date=_date(stale["date"], L)))
        else:
            lines.append(t(L, "of_none", crop=c, mandi=r.n(mandi)))
    if ref:
        kw = dict(offer=o, crop=c, place=r.n(ref["mandi"]), price=_money(ref["price_rs_qtl"]), market=ref["market"],
                  date=_date(ref["date"], L), gap=_money(abs(res["gap_rs_qtl"])))
        head = t(L, "of_" + res["verdict"], **kw)
        lines = [head] + lines
    else:
        lines.insert(0, t(L, "of_noref", offer=o, crop=c))
    best = res.get("best_elsewhere")
    if best:
        bp = sale_text.place(best, L)
        if res.get("best_gain_rs_qtl", 0) > 0:
            lines.append(t(L, "of_better", place=bp, net=_money(best["net_rs_qtl"]),
                           gain=_money(res["best_gain_rs_qtl"]), hand=_money(res["offer_in_hand_rs_qtl"])))
        else:
            lines.append(t(L, "of_keep", place=bp, net=_money(best["net_rs_qtl"]),
                           hand=_money(res["offer_in_hand_rs_qtl"])))
    if res.get("msp"):
        d = res["msp"]["offer_minus_msp_rs_qtl"]
        lines.append(t(L, "of_msp", msp=_money(res["msp"]["msp_rs_qtl"]), gap=_money(abs(d)),
                       ab=t(L, "of_above" if d >= 0 else "of_below")))
    lines.append(t(L, "of_src"))
    note = _assumed(f, r) if not f.get("place") else None
    if note:
        lines.append(note)
    return "\n".join(lines)


def distress(f, r, message, history, out):
    """One calm line, at most 3 options from the tools, then the Kisan Call Centre. No bare price list."""
    import msp_data
    import nearest_mandi as nm
    import sale_text
    import sell_advisor
    L, crop = r.lang, f.get("crop")
    origin = f.get("origin") or DEFAULT_BUY_MANDI
    lines = [t(L, "ds_calm")]
    opts = []
    if crop:
        qty = f.get("quantity_qtl")
        best = r.call("get_best_sale", sell_advisor.tool_get_best_sale, crop=crop, quantity_qtl=qty,
                      origin_mandi=origin)
        b = best.get("best") if isinstance(best, dict) and "error" not in best else None
        if b and b.get("kind") != "local" and best.get("local"):
            opts.append(t(L, "ds_better", place=sale_text.place(b, L), net=_money(b["net_rs_qtl"]),
                          local=_money(best["local"]["net_rs_qtl"])))
        elif b:
            opts.append(t(L, "ds_best_here", place=sale_text.place(b, L), net=_money(b["net_rs_qtl"])))
        else:
            r.drop("get_best_sale")
        if crop == "Wheat":
            opts.append(t(L, "ds_msp", msp=_money(nm.WHEAT_MSP_RS_QTL)))
        else:
            sw = r.call("get_sell_or_wait", sell_advisor.tool_get_sell_or_wait, crop=crop, quantity_qtl=qty,
                        origin_mandi=origin, days=3)
            w, err = (sw.get("wait"), sw.get("model_error")) if isinstance(sw, dict) else (None, None)
            if w and err:
                opts.append(t(L, "ds_wait", days=t(L, "days", n=sw["days"]), price=_money(w["price_rs_qtl"]),
                              mape=f"{err['mape_pct']:g}"))
            elif isinstance(sw, dict) and sw.get("break_even_rise_rs_qtl") is not None:
                opts.append(t(L, "ds_wait_cost", days=t(L, "days", n=sw["days"]),
                              cost=_money(sw["break_even_rise_rs_qtl"])))
            else:
                r.drop("get_sell_or_wait")
    if not opts:
        opts = [t(L, "ds_gen_mandi"), t(L, "ds_gen_wait"), t(L, "ds_msp", msp=_money(nm.WHEAT_MSP_RS_QTL))]
    lines += [f"{i}. {o}" for i, o in enumerate(opts[:3], 1)]
    lines.append(t(L, "ds_kcc", kcc=msp_data.kcc_number()))
    c = r.n(crop) if crop else None
    out["followups"] = ([r.chip("fu_where_crop", crop=c), r.chip("fu_wait")] if c else
                        [r.chip("fu_where_crop", crop=r.n(x)) for x in SUPPORTED_CROPS[:3]])
    return "\n".join(lines)


# ── Chips ────────────────────────────────────────────────────────────────────
def _best_sell_mandi(r):
    """The sell mandi the answer recommended (for the 'Cost to <mandi>?' chip)."""
    for x in r.results:
        res = x.get("result")
        if x["tool"] in ("get_best_sale", "get_sell_or_wait", "get_split_sale") and isinstance(res, dict):
            b = res.get("best") or res.get("today") or ((res.get("plans") or {}).get("all_now") or {}).get("now")
            if b and b.get("kind") != "local" and b.get("mandi") != res.get("origin_mandi"):
                return b["mandi"]
        if x["tool"] == "get_recommendations" and isinstance(res, dict) and res.get("options"):
            best = max(res["options"], key=lambda o: float(o.get("net_profit_per_qtl") or 0))
            if best.get("sell_at") in SUPPORTED_SELL_MANDIS and best.get("net_profit_per_qtl", 0) > 0:
                return best["sell_at"]
    return None


def _chips(f, r, out) -> list:
    if out.get("followups") is not None:
        return out["followups"][:3]
    intent, crop = f["intent"], f.get("crop")
    c = r.n(crop) if crop else None
    origin = f.get("origin") or DEFAULT_BUY_MANDI
    place = f.get("place") or origin
    other = next(m for m in SUPPORTED_BUY_MANDIS + SUPPORTED_SELL_MANDIS if m != place)
    nearby_res = next((x["result"] for x in r.results if x["tool"] == "get_nearby_options"
                       and isinstance(x["result"], dict) and "error" not in x["result"]), None)
    if nearby_res:
        import chat_flow
        return chat_flow._nearby_chips(nearby_res, r.lang, r.chip)
    if intent == "price_today" and c:
        chips = [r.chip("fu_where_crop", crop=c), r.chip("fu_trend", crop=c)]
        chips.append(r.chip("fu_tomorrow", crop=c) if f.get("time") != "tomorrow"
                     else r.chip("fu_price_in", crop=c, mandi=r.n(other)))
        return chips
    if intent == "mandi_overview":
        import chat_flow
        ov = next((x["result"] for x in r.results if x["tool"] == "get_mandi_overview"), None)
        return chat_flow._overview_chips(ov if isinstance(ov, dict) and "error" not in ov else None, r.lang, r.chip)
    if intent == "compare":
        top = crop or SUPPORTED_CROPS[1]
        return [r.chip("fu_where_crop", crop=r.n(top)), r.chip("fu_trend", crop=r.n(top))]
    if intent == "trend" and c:
        return [r.chip("fu_where_crop", crop=c), r.chip("fu_wait")]
    if intent in ("where_to_sell", "earnings") and c:
        tgt = f.get("target") or _best_sell_mandi(r) or "Delhi"
        return [r.chip("fu_wait"), r.chip("fu_cost", mandi=r.n(tgt)), r.chip("fu_trend", crop=c)]
    if intent in ("sell_or_wait", "storage") and c:
        split = any(x["tool"] == "get_split_sale" for x in r.results)
        return [r.chip("fu_where_crop", crop=c), r.chip("fu_wait7" if split else "fu_split"),
                r.chip("fu_freight", mandi=r.n(f.get("target") or _best_sell_mandi(r) or "Delhi"))]
    if intent == "cost":
        chips = [r.chip("fu_where_crop", crop=c)] if c else [r.chip("fu_where")]
        chips.append(r.chip("fu_fee") if f.get("sub") != "fee" else r.chip("fu_freight", mandi=r.n("Delhi")))
        return chips
    if intent in ("season", "money_target") and c:
        return [r.chip("fu_where_crop", crop=c), r.chip("fu_trend", crop=c), r.chip("fu_wait")]
    if intent == "multi_crop":
        return [r.chip("fu_where_crop", crop=r.n(x)) for x, _ in (f.get("crop_qty") or [])[:3]]
    if intent == "truck_share":
        return ([r.chip("fu_where_crop", crop=c)] if c else [r.chip("fu_where")]) + [r.chip("fu_fee")]
    if intent == "offer_check" and c:
        return [r.chip("fu_where_crop", crop=c), r.chip("fu_wait"), r.chip("fu_trend", crop=c)]
    if intent == "msp":
        chips = [r.chip("fu_proc")] if f.get("sub") != "procurement" else []
        return chips + [r.chip("fu_where_crop", crop=r.n("Wheat")), r.chip("fu_prices_in", mandi=r.n(origin))]
    if intent == "mandi_info":
        if f.get("sub") == "nearest":
            return [r.chip("fu_nearby_crop", crop=r.n(x)) for x in SUPPORTED_CROPS[:3]]
        return [r.chip("fu_prices_in", mandi=r.n(place)), r.chip("fu_nearest")]
    return []


# ── Entry ────────────────────────────────────────────────────────────────────
# ── Truck sharing, paperwork, trust (2026-12-07) ────────────────────────────
def truck_share(f, r, message, history):
    """Several farmers in one vehicle: tier for the total, each one's freight alone vs shared, the saving."""
    import sale_text
    import truck_share as ts
    L = r.lang
    shares = f.get("shares") or []
    if len(shares) < 2:
        q = f.get("quantity_qtl")
        shares = ts.parse_shares(f"{q:g} quintal")["shares"] if q else []
    origin = f.get("origin") or DEFAULT_BUY_MANDI
    res = r.call("share_truck", ts.tool_share_truck, shares=shares, origin_mandi=origin, crop=f.get("crop"),
                 to_mandi=f.get("target"))
    if not isinstance(res, dict) or "error" in res:
        r.drop("share_truck")
        return t(L, "ask_share_qty")
    dest = res["destination"]
    if res.get("local"):
        return t(L, "sh_local", crop=r.n(f.get("crop")), place=sale_text.place(dest, L))
    place = sale_text.place(dest, L) if dest.get("kind") not in ("target", "default") else r.n(dest["mandi"])
    lines = [t(L, "sh_head", total=_qty(res["total_qtl"], L), place=place, km=f"{res['distance_km']:g}",
               veh=sale_text.vehicles(res["shared_plan"], L), freight=sale_text.rs(res["shared_total_rs"]))]
    fs = res["farmers"]
    if len({x["quantity_qtl"] for x in fs}) == 1:
        x = fs[0]
        lines.append(t(L, "sh_each_same", n=len(fs), q=_qty(x["quantity_qtl"], L), alone=sale_text.rs(x["alone_rs"]),
                       veh=sale_text.vehicles(x["alone_plan"], L), shared=sale_text.rs(x["shared_rs"]),
                       save=sale_text.rs(x["saving_rs"])))
    else:
        for i, x in enumerate(fs[:4], 1):
            lines.append(t(L, "sh_each", i=i, q=_qty(x["quantity_qtl"], L), alone=sale_text.rs(x["alone_rs"]),
                           veh=sale_text.vehicles(x["alone_plan"], L), shared=sale_text.rs(x["shared_rs"]),
                           save=sale_text.rs(x["saving_rs"])))
        if res["saving_total_rs"] > 0:
            lines.append(t(L, "sh_total", save=sale_text.rs(res["saving_total_rs"])))
    if res["saving_total_rs"] <= 0:
        lines.append(t(L, "sh_none"))
    lines.append(t(L, "sh_basis", rate=f"{res['rate_rs_per_qtl_km']:g}"))
    if f.get("split") in ("equal", "two"):
        lines.append(t(L, "sh_" + f["split"], total=_qty(res["total_qtl"], L), n=len(fs)))
    note = _assumed(f, r)
    if note:
        lines.append(note)
    return "\n".join(lines)


def paperwork(f, r, message, history, out):
    """Payment timing / J-form / eNAM / payment dispute: honest line + who to ask + a chip back to prices."""
    import msp_data
    L, sub = r.lang, f.get("sub") or "papers"
    kcc = msp_data.kcc_number()
    refer = {"dispute": "pw_refer_dispute", "enam": "pw_refer_enam"}.get(sub, "pw_refer")
    mandi = f.get("place") if f.get("place") in SUPPORTED_BUY_MANDIS + SUPPORTED_SELL_MANDIS else \
        (f.get("origin") or DEFAULT_BUY_MANDI)
    out["followups"] = [r.chip("fu_prices_in", mandi=r.n(mandi)), r.chip("fu_where")]
    return "\n".join([t(L, "pw_" + sub), t(L, refer, kcc=kcc)])


def trust(f, r, message, history, out):
    """Where prices come from, how right the estimates are, the 7-day limit, live vs estimate."""
    import help_desk
    import sale_text
    L, sub, crop = r.lang, f.get("sub") or "source", f.get("crop")
    info = r.call("get_data_info", help_desk.tool_get_data_info)
    err = info.get("error_by_horizon") or {}
    mandi = f.get("place") or f.get("origin") or DEFAULT_BUY_MANDI
    chips = [r.chip("fu_prices_in", mandi=r.n(mandi))]
    lines = []
    if sub == "source":
        lines.append(t(L, "tr_source"))
        if info.get("history_from"):
            lines.append(t(L, "tr_dates", start=_date(info["history_from"], L), end=_date(info["history_to"], L)))
        if info.get("model"):
            lines.append(t(L, "tr_model_demo" if info.get("data_source") == "synthetic" else "tr_model",
                           model=info["model"]))
        chips.append(r.chip("fu_accuracy"))
    elif sub == "accuracy":
        if all(h in err for h in (1, 3, 7)):
            lines.append(t(L, "tr_acc_head"))
            lines.append(t(L, "tr_acc_line", h1=t(L, "tr_h1"), h3=t(L, "tr_h3"), h7=t(L, "tr_h7"),
                           p1=f"{round(err[1]):g}", p3=f"{round(err[3]):g}", p7=f"{round(err[7]):g}"))
            p = err[3] / 100
            lines.append(t(L, "tr_acc_eg", lo=sale_text.rs(1000 * (1 - p)), hi=sale_text.rs(1000 * (1 + p))))
        elif info.get("overall_error_pct") is not None:
            lines.append(t(L, "tr_acc_one", p=f"{round(info['overall_error_pct']):g}"))
        else:
            lines.append(t(L, "tr_acc_none"))
        if info.get("data_source") == "synthetic":
            lines.append(t(L, "tr_model_demo", model=info.get("model") or "price"))
        lines.append(t(L, "tr_acc_live"))
        chips.append(r.chip("fu_source"))
    elif sub == "horizon":
        lines.append(t(L, "tr_horizon"))
        if crop:
            import nearest_mandi as nm
            import seasonality
            nxt = nm._today().month % 12 + 1
            sea = r.call("get_seasonality", seasonality.tool_get_seasonality, crop=crop)
            row = next((x for x in (sea or {}).get("months") or [] if x["month"] == nxt), None) \
                if isinstance(sea, dict) and "error" not in sea else None
            if row:
                lines.append(t(L, "tr_horizon_season", crop=r.n(crop), m=_month(L, nxt), avg=_money(row["avg_rs_qtl"]),
                               lo=_money(row["low_year_rs_qtl"]), hi=_money(row["high_year_rs_qtl"])))
            else:
                r.drop("get_seasonality")
            chips.insert(0, r.chip("fu_tomorrow", crop=r.n(crop)))
        else:
            lines.append(t(L, "tr_horizon_ask"))
            chips.append(r.chip("fu_tomorrow", crop=r.n(SUPPORTED_CROPS[0])))
    else:  # certain
        lines.append(t(L, "tr_certain"))
        lines.append(t(L, "tr_certain_live"))
        if 3 in err:
            lines.append(t(L, "tr_certain_est", p=f"{round(err[3]):g}", h=t(L, "tr_h3")))
        elif info.get("overall_error_pct") is not None:
            lines.append(t(L, "tr_certain_est1", p=f"{round(info['overall_error_pct']):g}"))
        lines.append(t(L, "tr_certain_check"))
        chips.append(r.chip("fu_accuracy"))
    out["followups"] = chips[:3]
    return "\n".join(lines)


HANDLERS = {"price_today": price_today, "mandi_overview": mandi_overview, "compare": compare, "trend": trend,
            "where_to_sell": where_to_sell, "earnings": earnings, "sell_or_wait": sell_or_wait, "cost": cost,
            "storage": storage, "msp": msp, "mandi_info": mandi_info, "offer_check": offer_check,
            "multi_crop": multi_crop, "season": season, "money_target": money_target, "truck_share": truck_share}
SPECIAL = {"smalltalk": smalltalk, "out_of_scope": out_of_scope, "unclear": unclear, "distress": distress,
           "paperwork": paperwork, "trust": trust}


def _dispatch(f, r, message, history, out):
    intent = f["intent"]
    if intent in SPECIAL:
        return SPECIAL[intent](f, r, message, history, out)
    return HANDLERS[intent](f, r, message, history)


def answer(frame: dict, message: str, history: list | None = None, lang: str = "en", commodity: str | None = None) -> dict:
    """
    Deterministic short answer for a frame from intent_router.understand (never raises).
    commodity: a crop outside our 4 (market_tools.find_commodity) -> today's live price only.
    """
    r = _Run(lang)
    out = {"lang": lang, "followups": None, "intent": frame.get("intent")}
    if commodity:
        out["followups"] = [r.chip("fu_prices_in", mandi=r.n(frame.get("place") or DEFAULT_BUY_MANDI))] + [
            r.chip("fu_price_in", crop=r.n(c), mandi=r.n(frame.get("place") or DEFAULT_BUY_MANDI))
            for c in SUPPORTED_CROPS[:2]]
    try:
        reply = (commodity_price(frame, r, message, history or [], commodity) if commodity
                 else _dispatch(frame, r, message, history or [], out))
    except Exception as e:  # never let one handler crash the chat
        logging.exception(f"farmer_answers failed for {frame.get('intent')}: {e}")
        reply = t(lang, "generic_err")
    if frame.get("unit_conv") and frame.get("count") and frame.get("unit_kg") and frame.get("quantity_qtl"):
        reply = t(lang, "unit_conv", n=f"{frame['count']:g}", unit=t(lang, "unit_name_" + frame["unit"]),
                  kg=f"{frame['unit_kg']:g}", q=_qty(frame["quantity_qtl"], lang)) + "\n" + reply
    try:
        chips = _chips(frame, r, out)
    except Exception as e:  # chips are optional
        logging.warning(f"chips skipped: {e}")
        chips = []
    return {"reply": reply, "tools_used": r.tools, "tool_results": r.results, "card_results": r.card,
            "followups": [c for c in chips if c.get("text") and c["text"] != message][:3],
            "intent": out.get("intent") or frame.get("intent"), "lang": out["lang"],
            "switch_lang": out.get("switch_lang"), "repeat_ok": out.get("repeat_ok", False)}
