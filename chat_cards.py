"""
chat_cards.py
=============
Recommendation cards for the AgriBot chat (phase 5).

A card is a small JSON object that the chat panel renders as a visual summary:
crop, quantity, origin, best mandi, net profit per quintal, total profit for
the quantity, distance, best day to sell and a top-3 mandi comparison.

Every number in a card is copied from a tool result (chat_engine.tool_*),
never from LLM text. The only arithmetic is total = net profit per quintal x
the farmer's quantity, the same rule the reply text follows.

Optional parts degrade gracefully:
  * table_best_time_to_sell.csv missing     -> no "best_time" key (row hidden)
  * table_multi_mandi_comparison.csv missing -> no "local" key (row hidden)
  * no recommendation data at all            -> no card (the text reply still answers)

Live sell-today card (get_live_sell_options with live prices today): best market with
real market + district name, today's price and range, "you get" per quintal after
transport + mandi fee + loading, top 3, "No price today: <mandis>", the model's
prediction (demo data) on its own row and the live-vs-predicted gap note.
"""

import logging

from chat_scope import (
    DEFAULT_BUY_MANDI, SUPPORTED_BUY_MANDIS, SUPPORTED_CROPS, SUPPORTED_MANDIS,
    canonical_crop, canonical_mandi, find_mandis, fmt_inr, local_name,
)
from lang_data import norm_lang, t, translate_advice

# Tools whose result can be turned into a card.
# calculate_profit is left out: it uses the farmer's own prices, which a recommendation card would contradict.
CARD_TOOLS = ("get_recommendations", "get_price_forecast", "get_live_price")
# get_live_sell_options with live prices today gets its own "live_sell" card (_live_card) with a
# "Live Agmarknet · <date>" badge; without live prices the card falls back to the predicted one.


def _money(v) -> str:
    v = float(v)
    return fmt_inr(v, 0 if v == int(v) else 2)


def _quantity_from(message: str, history: list | None):
    """Quantity in quintal from the message, else from the latest earlier user turn that had one."""
    from offline_bot import parse_quantity
    q = parse_quantity(message or "")
    if q:
        return q
    for h in reversed(history or []):
        if h.get("role") == "user":
            q = parse_quantity(h.get("content", ""))
            if q:
                return q
    return None


def _pick_context(tool_results: list):
    """
    From the tools that ran, find (crop, origin, recommendations result, focus mandi).
    A recommendations result is reused as-is; a forecast / live price / profit call
    for one mandi becomes a card focused on that mandi.
    """
    rec = None
    crop = origin = focus = None
    for tr in tool_results or []:
        name, args, res = tr.get("tool"), tr.get("args") or {}, tr.get("result") or {}
        if name == "get_live_sell_options" and isinstance(res, dict) and "error" not in res:
            # No live price today (else the live card is used): the card shows the model's
            # prediction for this crop and origin, the same fallback the reply gives.
            c = canonical_crop(res.get("crop") or args.get("crop"))
            if c:
                crop = c
                origin = canonical_mandi(res.get("origin_mandi") or args.get("origin_mandi"),
                                         SUPPORTED_BUY_MANDIS) or origin
            continue
        if name not in CARD_TOOLS or not isinstance(res, dict) or "error" in res:
            continue
        c = canonical_crop(res.get("crop") or args.get("crop"))
        if not c:
            continue
        m = canonical_mandi(args.get("mandi") or res.get("mandi"))
        if name == "get_live_price" and not m:
            continue  # today's price in all mandis is not a selling recommendation
        crop = c
        if name == "get_recommendations" and res.get("options"):
            rec = res
            origin = res.get("origin_mandi") or origin
        else:
            if m and m not in SUPPORTED_BUY_MANDIS:
                focus = m
            o = canonical_mandi(args.get("origin_mandi"), SUPPORTED_BUY_MANDIS)
            if o:
                origin = o
    if rec and rec.get("crop") != crop:
        rec = None  # the last tool was about another crop
    return crop, origin, rec, focus


def local_sale(rec) -> dict | None:
    """
    "Sell locally" advice when every trip loses money after costs.

    In the recommendation data net_profit_per_qtl = (sell - price at the origin mandi) - costs,
    i.e. the gain over selling at the farmer's own mandi. If even the best mandi is negative,
    selling locally (at buy_price_rs_qtl, the origin's latest price) is the better choice.
    Returns {"mandi", "price_rs_qtl", "best_trip"} (numbers copied from the tool result) or None.
    """
    if not isinstance(rec, dict) or "error" in rec or not rec.get("options"):
        return None
    opts = [o for o in rec["options"] if o.get("sell_at") in SUPPORTED_MANDIS]
    if not opts:
        return None
    best = max(opts, key=lambda o: float(o["net_profit_per_qtl"]))
    try:
        price = float(best.get("buy_price_rs_qtl"))
    except (TypeError, ValueError):
        return None
    if float(best["net_profit_per_qtl"]) >= 0 or price <= 0:
        return None
    return {"mandi": rec.get("origin_mandi") or DEFAULT_BUY_MANDI, "price_rs_qtl": price, "best_trip": best}


def _option_row(o: dict, lang: str, qty) -> dict:
    row = {
        "mandi": o["sell_at"],
        "label": local_name(o["sell_at"], lang),
        "forecast_price": o["forecast_price_rs_qtl"],
        "forecast_price_inr": _money(o["forecast_price_rs_qtl"]),
        "buy_price": o["buy_price_rs_qtl"],
        "buy_price_inr": _money(o["buy_price_rs_qtl"]),
        "distance_km": o["distance_km"],
        "days_held": o["days_held"],
        "net_profit_per_qtl": o["net_profit_per_qtl"],
        "net_profit_per_qtl_inr": _money(o["net_profit_per_qtl"]),
    }
    if qty:
        total = round(float(o["net_profit_per_qtl"]) * qty, 2)
        row["total_profit"] = total
        row["total_profit_inr"] = _money(total)
    return row


def _summary(card: dict, lang: str) -> str:
    """
    One-line spoken summary for the 🔊 Suno button (numbers copied from the card).
    Also stores "summary_head" / "summary_tail" and the total-sentence templates, so the
    browser can rebuild the summary when the farmer changes the quantity on the card.
    """
    def pw(v):
        return t(lang, "profit" if v >= 0 else "loss")

    best = card["best"]
    focus = card.get("focus")
    b = focus or best  # "aur Delhi mein?" -> speak about Delhi first
    sl = card.get("sell_local")
    if sl and not focus:
        head = t(lang, "card_summary_local", crop=card["crop_label"], origin=sl["label"], price=sl["price_inr"])
        card["summary_head"] = head
        card["summary_tail"] = ""
        card["summary_net_key"] = "sell_local"
        tpl = t(lang, "card_summary_local_total", qty=t(lang, "qty", q="{q}"), amt="{amt}")
        card["summary_total_tpl"] = {"profit": tpl, "loss": tpl}
        line = head
        if card.get("quantity_qtl") and "total_profit_inr" in sl:
            line += " " + t(lang, "card_summary_local_total", qty=t(lang, "qty", q=f"{card['quantity_qtl']:g}"),
                            amt=sl["total_profit_inr"])
        return line
    if focus:
        head = t(lang, "card_summary_pick", crop=card["crop_label"], mandi=focus["label"],
                 pword=pw(focus["net_profit_per_qtl"]), profit=_money(abs(focus["net_profit_per_qtl"])))
    else:
        head = t(lang, "card_summary", crop=card["crop_label"], mandi=best["label"],
                 pword=pw(best["net_profit_per_qtl"]), profit=_money(abs(best["net_profit_per_qtl"])))
    tail = []
    if focus:
        tail.append(t(lang, "card_summary_best", mandi=best["label"], pword=pw(best["net_profit_per_qtl"]),
                      profit=_money(abs(best["net_profit_per_qtl"]))))
    bt = card.get("best_time")
    if bt and bt.get("advice_label"):
        tail.append(t(lang, "card_summary_time", advice=bt["advice_label"]))
    card["summary_head"] = head
    card["summary_tail"] = " ".join(tail)
    card["summary_net_key"] = "focus" if focus else "best"
    q_tpl = t(lang, "qty", q="{q}")
    card["summary_total_tpl"] = {
        "profit": t(lang, "card_summary_total", qty=q_tpl, pword=pw(1), amt="{amt}"),
        "loss": t(lang, "card_summary_total", qty=q_tpl, pword=pw(-1), amt="{amt}"),
    }
    line = head
    if card.get("quantity_qtl") and "total_profit" in b:
        line += " " + t(lang, "card_summary_total", qty=t(lang, "qty", q=f"{card['quantity_qtl']:g}"),
                        pword=pw(b["total_profit"]), amt=_money(abs(b["total_profit"])))
    if card["summary_tail"]:
        line += " " + card["summary_tail"]
    return line


def _timing_section(crop: str, origin: str, qty, lang: str):
    """
    "Sell today or wait?" rows (sell_timing.py, built on best_time_to_sell results):
    today / in 3 days / in 7 days net profit per quintal. None when that data is missing.
    """
    try:
        from sell_timing import tool_get_sell_timing
        res = tool_get_sell_timing(crop, origin)
        if not isinstance(res, dict) or "error" in res or not res.get("rows"):
            return None
        rows = []
        for r in res["rows"]:
            row = {
                "key": r["key"], "days_ahead": r["days_ahead"], "is_best": bool(r["is_best"]),
                "date": r.get("date") or "", "mandi": r["sell_at"], "label": local_name(r["sell_at"], lang),
                "net_profit_per_qtl": r["net_profit_per_qtl"],
                "net_profit_per_qtl_inr": _money(r["net_profit_per_qtl"]),
            }
            if qty:
                total = round(float(r["net_profit_per_qtl"]) * qty, 2)
                row["total_profit"] = total
                row["total_profit_inr"] = _money(total)
            rows.append(row)
        all_loss = all(float(r["net_profit_per_qtl"]) < 0 for r in res["rows"])
        return {"all_loss": all_loss,
                "all_loss_note": t(lang, "tm_all_loss", origin=local_name(origin, lang)) if all_loss else "",
                "synthetic": res.get("data_source") == "synthetic", "data_source": res.get("data_source"),
                "advice": res.get("advice", ""), "advice_label": translate_advice(res.get("advice", ""), lang),
                "best_days_ahead": res.get("best_days_ahead"), "rows": rows}
    except Exception as e:  # optional section: hide it on any problem
        logging.warning(f"timing section skipped: {e}")
        return None


# ── Live "sell today" card (get_live_sell_options) ──────────────────────────
def _live_sell_result(tool_results: list):
    """The latest get_live_sell_options result that has live prices today, or None."""
    for tr in reversed(tool_results or []):
        res = tr.get("result")
        if (tr.get("tool") == "get_live_sell_options" and isinstance(res, dict)
                and "error" not in res and res.get("live_available") and res.get("top3")):
            return res
    return None


def _live_row(o: dict, lang: str, qty) -> dict:
    row = {
        "mandi": o["mandi"],
        "label": t(lang, "ls_place", market=o["market"], district=local_name(o["district"], lang)),
        "market": o["market"],
        "district": o["district"],
        "main_market": o.get("main_market", False),
        "live_price": o["live_price_rs_qtl"],
        "live_price_inr": _money(o["live_price_rs_qtl"]),
        "range_min_inr": _money(o["range_min_rs_qtl"]),
        "range_max_inr": _money(o["range_max_rs_qtl"]),
        "distance_km": o["distance_km"],
        "days_held": 0,
        "transport_cost_inr": _money(o["transport_cost"]),
        "mandi_fee_inr": _money(o["mandi_fee"]),
        "loading_cost_inr": _money(o["loading_cost"]),
        "spoilage_cost_inr": _money(o.get("spoilage_cost", 0)),
        "net_profit_per_qtl": o["net_per_qtl"],
        "net_profit_per_qtl_inr": _money(o["net_per_qtl"]),
    }
    if qty:
        total = round(float(o["net_per_qtl"]) * qty, 2)
        row["total_profit"] = total
        row["total_profit_inr"] = _money(total)
    return row


def _live_card(res: dict, message: str, history, lang: str, data_source: str, form: dict | None):
    qty = float(form["quantity_qtl"]) if form and form.get("quantity_qtl") else _quantity_from(message, history)
    origin = res.get("origin_mandi") or DEFAULT_BUY_MANDI
    top3 = [_live_row(o, lang, qty) for o in res["top3"]]
    for i, r in enumerate(top3):
        r["is_best"] = i == 0
        r["is_focus"] = False
    best = top3[0]
    card = {
        "type": "live_sell",
        "live": True,
        "live_date": res.get("arrival_date") or "",
        "crop": res["crop"],
        "crop_label": local_name(res["crop"], lang),
        "quantity_qtl": qty,
        "origin": origin,
        "origin_label": local_name(origin, lang),
        "best": best,
        "comparison": top3,
        "no_price_today": [local_name(m, lang) for m in res.get("mandis_without_data") or []],
        "not_reached": [local_name(m, lang) for m in res.get("mandis_not_reached") or []],
        "data_source": data_source,
        "lang": lang,
    }
    pred = res.get("prediction")
    if pred:
        card["predicted"] = {
            "synthetic": pred.get("data_source") == "synthetic",
            "mandi": pred["sell_at"],
            "mandi_label": local_name(pred["sell_at"], lang),
            "forecast_price_inr": _money(pred["forecast_price_rs_qtl"]),
            "days": pred.get("days_ahead"),
            "sell_local": bool(pred.get("sell_local")),
        }
    if res.get("big_gap_mandis"):
        items = ", ".join(t(lang, "ls_gap_item", mandi=local_name(g["mandi"], lang),
                            pred=_money(g["predicted_price_rs_qtl"]), live=_money(g["live_price_rs_qtl"]),
                            gap=f"{g['gap_pct']:+g}") for g in res["big_gap_mandis"])
        from chat_scope import gap_key
        card["gap_note"] = t(lang, gap_key(), items=items)
    line = t(lang, "card_summary_live", crop=card["crop_label"], mandi=best["label"],
             net=best["net_profit_per_qtl_inr"])
    card["summary_head"] = line
    card["summary_tail"] = ""
    card["summary_net_key"] = "best"
    live_tpl = t(lang, "card_summary_live_total", qty=t(lang, "qty", q="{q}"), amt="{amt}")
    card["summary_total_tpl"] = {"profit": live_tpl, "loss": live_tpl}
    if qty and "total_profit_inr" in best:
        line += " " + t(lang, "card_summary_live_total", qty=t(lang, "qty", q=f"{qty:g}"),
                        amt=best["total_profit_inr"])
    card["summary"] = line
    timing = _timing_section(card["crop"], origin, qty, lang)
    if timing:
        card["timing"] = timing
    return card


def _nearby_result(tool_results: list):
    """The latest successful get_nearby_options result (fallback chain), or None."""
    for tr in reversed(tool_results or []):
        res = tr.get("result")
        if tr.get("tool") == "get_nearby_options" and isinstance(res, dict) and "error" not in res:
            return res
    return None


def _nearby_card(res: dict, lang: str, data_source: str) -> dict:
    """
    Card for the fallback chain (nearest_mandi.py): status of the farmer's mandi, ranked nearby
    mandis with the best one highlighted, same-district markets, today's live prices in the state and,
    for wheat, the MSP reference. Every text is localized here; every number is from the tool JSON.
    """
    import nearest_mandi as nf
    from chat_scope import fmt_inr

    def money(v):
        v = float(v)
        return fmt_inr(v, 0 if v == int(v) else 2)

    crop, center, qty = res["crop"], res["mandi"], res.get("quantity_qtl")
    qty_txt = t(lang, "qty", q=f"{qty:g}") if qty else None
    rows = []
    for o in res.get("nearest") or []:
        rows.append({
            "mandi": o["mandi"], "label": nf.near_label(o, lang), "km": o["distance_km"],
            "km_label": f"{o['distance_km']} {t(lang, 'km_u')}",
            "price_inr": money(o["price_rs_qtl"]), "src_label": nf.source_label(o, lang),
            "net_per_qtl": o["net_per_qtl"], "net_inr": money(o["net_per_qtl"]),
            "total_inr": money(o["total_net_rs"]) if qty and "total_net_rs" in o else None,
            "is_best": bool(o.get("is_best")),
        })
    best = next((r for r in rows if r["is_best"]), None)
    district = [{"label": d["market"], "price_inr": money(d["price_rs_qtl"]), "stale": d["stale"],
                 "when": t(lang, "nf_card_last" if d["stale"] else "nf_card_on", date=nf.fmt_date(d["date"], lang))}
                for d in res.get("district_markets") or []]
    ls = res.get("live_state") or {}
    live = [{"label": f"{o['market']} ({o['district']})", "price_inr": money(o["price_rs_qtl"]),
             "km_label": (f"~{o['distance_km']} {t(lang, 'km_u')}" if o.get("distance_km") is not None else "")}
            for o in ls.get("markets") or []]
    status = nf.status_line(res, lang)
    msp = nf.msp_line(res, lang)
    summary_parts = [status] if status else []
    if best:
        b = next(o for o in res["nearest"] if o.get("is_best"))
        summary_parts.append(t(lang, "nf_best", mandi=local_name(b["mandi"], lang), km=b["distance_km"],
                               net=money(b["net_per_qtl"]), total=nf._total(b, qty, lang)).replace("🏆 ", ""))
    elif res.get("nothing"):
        summary_parts.append(t(lang, "nf_nothing", crop=local_name(crop, lang), place=local_name(center, lang)))
    return {
        "type": "nearby",
        "crop": crop, "crop_label": local_name(crop, lang),
        "origin": center, "origin_label": local_name(center, lang),
        "quantity_qtl": qty, "qty_label": qty_txt,
        "status": status,
        "best": best,
        "best_title": t(lang, "nf_card_best"),
        "get_label": t(lang, "nf_card_get"),
        "total_label": t(lang, "nf_card_total", qty=qty_txt) if qty_txt else None,
        "rows": rows,
        "rows_title": t(lang, "nf_near_head", crop=local_name(crop, lang), place=local_name(center, lang)),
        "district": district,
        "district_title": t(lang, "nf_district_head", place=local_name(center, lang)),
        "live": live,
        "live_title": (t(lang, "nf_live_head", state=nf.state_name(ls.get("state", ""), lang),
                         date=nf.fmt_date(ls.get("date"), lang))
                       if live else t(lang, "nf_live_none", crop=local_name(crop, lang),
                                      state=nf.state_name(ls.get("state", ""), lang) or local_name(center, lang))),
        "msp": msp,
        "note": t(lang, "nf_costs_note") if rows else None,
        "nothing": bool(res.get("nothing")),
        "summary": " ".join(summary_parts),
        "data_source": data_source,
        "lang": lang,
    }


def _overview_result(tool_results: list):
    for tr in reversed(tool_results or []):
        res = tr.get("result")
        if tr.get("tool") == "get_mandi_overview" and isinstance(res, dict) and "error" not in res:
            return res
    return None


def _overview_card(res: dict, lang: str) -> dict:
    """
    Card for "which crops / all prices at <mandi>" (mandi_overview.py): a table of crop, price, date
    and source. Our crops first (live, else last reported), then wheat MSP, then the other commodities
    reported. Every number is from the get_mandi_overview JSON; every text is localized here.
    """
    import mandi_overview as mo
    import nearest_mandi as nf

    def money(v):
        return nf._money(v)

    rows = []
    for o in res.get("our_crops") or []:
        live = o["source"] == "live"
        rows.append({"crop": o["crop"], "icon": mo.CROP_ICONS.get(o["crop"], "🌱"),
                     "label": local_name(o["crop"], lang), "market": o["market"],
                     "price_inr": money(o["price_rs_qtl"]), "date_label": nf.fmt_date(o["date"], lang),
                     "src": "live" if live else "last", "src_label": t(lang, "ov_src_live" if live else "ov_src_last")})
    for c in res.get("missing_crops") or []:
        rows.append({"crop": c, "icon": mo.CROP_ICONS.get(c, "🌱"), "label": local_name(c, lang), "market": "",
                     "price_inr": "—", "date_label": "—", "src": "none", "src_label": ""})
    msp = res.get("msp")
    if msp:
        rows.append({"crop": "Wheat", "icon": "🌾", "label": local_name("Wheat", lang) + " MSP",
                     "market": msp["season"], "price_inr": money(msp["msp_rs_qtl"]), "date_label": msp["season"],
                     "src": "msp", "src_label": t(lang, "ov_src_msp")})
    others = [{"label": o["commodity"], "market": o["market"] if len(o["markets"]) == 1 else "",
               "price_inr": (money(o["price_rs_qtl"]) if len(o["markets"]) == 1 or o["low_rs_qtl"] == o["price_rs_qtl"]
                             else f"{money(o['low_rs_qtl'])}–{money(o['price_rs_qtl'])}"),
               "date_label": nf.fmt_date(o["date"], lang), "src_label": t(lang, "ov_src_live")}
              for o in res.get("others") or []]
    place = local_name(res["mandi"], lang)
    hi = res.get("highest")
    live_note = None
    if not any(o["source"] == "live" for o in res.get("our_crops") or []):
        live_note = (t(lang, "ov_live_none", district=local_name(res["district"], lang)) if res.get("api_ok")
                     else t(lang, "ov_live_down"))
    return {
        "type": "overview",
        "mandi": res["mandi"], "mandi_label": place,
        "title": t(lang, "ov_card_title", mandi=place),
        "place": f"{local_name(res['district'], lang)}, {nf.state_name(res['state'], lang)}",
        "cols": [t(lang, "ov_col_crop"), t(lang, "ov_col_price"), t(lang, "ov_col_date"), t(lang, "ov_col_src")],
        "rows": rows,
        "others": others,
        "others_more": max(0, int(res.get("others_total") or 0) - len(others)),
        "others_title": (t(lang, "ov_others_title", date=nf.fmt_date(max(o["date"] for o in res["others"]), lang))
                         if res.get("others") else None),
        "live_note": live_note,
        "highest": (t(lang, "ov_highest", crop=local_name(hi["crop"], lang), price=money(hi["price_rs_qtl"]),
                      market=hi["market"], date=nf.fmt_date(hi["date"], lang)).replace("**", "") if hi else None),
        "msp": mo.msp_text(lang),
        "source": t(lang, "ov_src"),
        "summary": mo.summary(res, lang),
        "data_source": "real",   # Agmarknet prices (live or history), whatever results/ holds
        "lang": lang,
    }


def _tool_result(tool_results: list, name: str):
    for tr in reversed(tool_results or []):
        res = tr.get("result")
        if tr.get("tool") == name and isinstance(res, dict) and "error" not in res:
            return res
    return None


def _compare_card(res: dict, lang: str) -> dict | None:
    """Comparison bars (market_tools.tool_compare_mandis): price, date, source and km per mandi."""
    import nearest_mandi as nf
    from market_tools import local_commodity
    rows = []
    for x in res.get("rows") or []:
        if x.get("price_rs_qtl") is None:
            continue
        live = x.get("source") == "live"
        rows.append({"mandi": x["mandi"], "mandi_label": local_name(x["mandi"], lang), "market": x.get("market") or "",
                     "price": float(x["price_rs_qtl"]), "price_inr": nf._money(x["price_rs_qtl"]),
                     "date_label": nf.fmt_date(x.get("date"), lang), "src": "live" if live else "last",
                     "src_label": t(lang, "ov_src_live" if live else "ov_src_last"),
                     "km_label": f"{x['distance_km']} km" if x.get("distance_km") else "",
                     "highest": bool(x.get("highest"))})
    if len(rows) < 2:
        return None
    crop = local_commodity(res["crop"], lang)
    top = next((r for r in rows if r["highest"]), rows[0])
    return {"type": "compare", "crop": res["crop"], "crop_label": crop,
            "title": t(lang, "cmp_card_title", crop=crop), "rows": rows, "max": max(r["price"] for r in rows),
            "high_label": t(lang, "cmp_card_high"),
            "note": t(lang, "cmp_card_note", origin=local_name(res.get("origin_mandi") or DEFAULT_BUY_MANDI, lang)),
            "source": t(lang, "cmp_card_src"),
            "summary": f"{crop}: {top['mandi_label']} {top['price_inr']}/qtl ({top['date_label']})",
            "data_source": "real", "lang": lang}


def _trend_card(res: dict, lang: str) -> dict | None:
    """Trend line with an arrow (price_trend.tool_get_price_trend): recorded daily prices, changes."""
    import nearest_mandi as nf
    pts = res.get("series") or []
    if not res.get("available") or len(pts) < 2:
        return None
    crop, mandi = local_name(res["crop"], lang), local_name(res["mandi"], lang)
    changes = []
    for key, lbl in (("week", "tr2_lbl_week"), ("month", "tr2_lbl_month"), ("same_week_last_year", "tr2_lbl_year")):
        c = res.get(key)
        if not c:
            continue
        sign = "+" if c["change_rs_qtl"] > 0 else "−" if c["change_rs_qtl"] < 0 else "±"
        changes.append({"label": t(lang, lbl), "dir": c["direction"], "arrow": c["arrow"],
                        "value": f"{sign}{nf._money(abs(c['change_rs_qtl']))} ({c['change_pct']:+g}%)",
                        "was": nf._money(c["price_rs_qtl"])})
    latest = res["latest"]
    return {"type": "trend", "crop": res["crop"], "crop_label": crop, "mandi": res["mandi"], "mandi_label": mandi,
            "title": t(lang, "tr2_card_title", crop=crop, mandi=mandi), "arrow": res.get("arrow") or "",
            "direction": res.get("direction") or "steady",
            "points": [[p["date"], p["price_rs_qtl"]] for p in pts],
            "first_label": nf.fmt_date(pts[0]["date"], lang), "last_label": nf.fmt_date(pts[-1]["date"], lang),
            "latest_inr": nf._money(latest["price_rs_qtl"]), "latest_date": nf.fmt_date(latest["date"], lang),
            "changes": changes, "source": t(lang, "tr2_card_src"),
            "summary": f"{crop}, {mandi}: {nf._money(latest['price_rs_qtl'])}/qtl {res.get('arrow') or ''}".strip(),
            "data_source": "real", "lang": lang}


def _sale_breakdown(o: dict, lang: str) -> list:
    """Per-quintal cost rows of one option (cost_model.trip_costs keys); zero rows are left out."""
    import sale_text as st
    d = st.days_text(o.get("wait_days") or 0, lang)
    rows = [{"label": t(lang, "sc_price"), "value": st.money(o["price_rs_qtl"]), "kind": "price"}]
    parts = [("freight_rs_qtl", t(lang, "sc_freight", veh=st.vehicles(o.get("vehicle_plan"), lang),
                                  km=f"{o.get('distance_km') or 0:g}")),
             ("fee_rs_qtl", t(lang, "sc_fee")), ("loading_rs_qtl", t(lang, "sc_loading")),
             ("transit_loss_rs_qtl", t(lang, "sc_transit")), ("holding_rs_qtl", t(lang, "sc_holding", days=d)),
             ("storage_loss_rs_qtl", t(lang, "sc_storage", days=d))]
    for key, label in parts:
        if float(o.get(key) or 0):
            rows.append({"label": label, "value": "− " + st.money(o[key]), "kind": "cost"})
    rows.append({"label": t(lang, "sc_net"), "value": st.money(o["net_rs_qtl"]), "kind": "net"})
    rows.append({"label": t(lang, "sc_total", qty=st.qty_text(o["quantity_qtl"], lang)),
                 "value": st.rs(o["net_total_rs"]), "kind": "total"})
    return rows


def _sale_card(tool: str, res: dict, lang: str, data_source: str) -> dict | None:
    """'sale' card (sell_advisor): the amount in big text, a why line, the local option, an expandable cost
    breakdown, assumptions and, for a wait, the model-estimate label with its usual error."""
    import re as _re

    import cost_model
    import sale_text as st
    if tool == "get_best_sale":
        lines, o, mode = st.best_lines(res, lang), res.get("best"), "best"
        headline_key = "sc_best"
    elif tool == "get_sell_or_wait":
        lines = st.wait_lines(res, lang)
        mode = "wait" if res.get("decision") == "wait" else "now"
        o = res.get("wait") if mode == "wait" else res.get("today")
        headline_key = "sc_wait" if mode == "wait" else "sc_now"
    else:
        lines, mode = st.split_lines(res, lang), "split"
        plan = (res.get("plans") or {}).get(res.get("decision") or "all_now") or {}
        o = plan.get("now") or plan.get("later")
        headline_key = "sc_split"
    if not lines or not o:
        return None
    crop = res["crop"]
    total = (res["plans"][res.get("decision") or "all_now"]["total_rs"] if mode == "split" else o["net_total_rs"])
    estimate = mode == "wait" or (mode == "split" and res.get("decision") != "all_now")
    err = (res.get("model_error") or {}).get("mape_pct")
    plain = lambda x: _re.sub(r"\*\*", "", x or "")
    card = {
        "type": "sale", "mode": mode, "crop": crop, "crop_label": local_name(crop, lang),
        "origin": res.get("origin_mandi"), "quantity_qtl": res.get("quantity_qtl"),
        "title": t(lang, "sc_title", icon={"Potato": "🥔", "Onion": "🧅", "Tomato": "🍅", "Wheat": "🌾"}.get(crop, "🌱"),
                   crop=local_name(crop, lang), qty=st.qty_text(res["quantity_qtl"], lang)),
        "headline": t(lang, headline_key, place=st.place(o, lang), days=st.days_text(res.get("days") or 3, lang)),
        "amount_inr": st.rs(total), "amount": round(float(total), 2),
        "per_qtl": t(lang, "sc_in_hand", net=st.money(o["net_rs_qtl"])),
        "why": plain(lines["why"]), "local": plain(st.local_line(res, lang)),
        "weather": plain(st.weather_line(res.get("weather"), crop, res.get("origin_mandi") or "", lang)),
        "estimate": t(lang, "sc_estimate", mape=f"{err:g}" if err is not None else "?") if estimate else "",
        "breakdown_title": t(lang, "sc_breakdown"), "breakdown": _sale_breakdown(o, lang),
        "assume_title": t(lang, "sc_assume"),
        "assumptions": [st.assume_line({"freight_rate_rs_per_qtl_km": cost_model.FREIGHT_PER_QTL_KM,
                                        "vehicle_plan": o.get("vehicle_plan") or {"billed_qtl": 0}}, lang)],
        "source": t(lang, "sc_src"), "data_source": data_source if estimate else "real",
        "summary": plain(lines["head"]) + " " + plain(lines["why"]), "lang": lang,
    }
    if res.get("msp"):
        card["msp"] = t(lang, "pt_msp", msp=st.money(res["msp"]["msp_rs_qtl"]))
    return card


SALE_TOOLS = ("get_split_sale", "get_sell_or_wait", "get_best_sale")


def _stamp(card):
    """Date for the WhatsApp share text: today's live price date, else today's date."""
    if card is not None:
        from datetime import date
        card["as_of"] = card.get("live_date") or date.today().isoformat()
    return card


def build_card(tool_results: list, message: str = "", history: list | None = None,
               lang: str = "en", data_source: str = "unknown", form: dict | None = None):
    """
    Build a recommendation card from the tools that ran, or None if no card fits.

    form : optional {"crop", "quantity_qtl", "origin_mandi"} from farmer mode; it supplies
           the quantity and guarantees a card even if no tool ran yet.
    """
    from chat_engine import tool_get_mandi_comparison, tool_get_recommendations

    lang = norm_lang(lang)
    try:
        for name in SALE_TOOLS:
            sale = _tool_result(tool_results, name)
            card = _sale_card(name, sale, lang, data_source) if sale else None
            if card:
                return _stamp(card)
        nearby = _nearby_result(tool_results)
        if nearby:
            return _stamp(_nearby_card(nearby, lang, data_source))
        cmp = _tool_result(tool_results, "compare_mandis")
        card = _compare_card(cmp, lang) if cmp else None
        if card:
            return _stamp(card)
        trend = _tool_result(tool_results, "get_price_trend")
        card = _trend_card(trend, lang) if trend else None
        if card:
            return _stamp(card)
        overview = _overview_result(tool_results)
        if overview:
            return _stamp(_overview_card(overview, lang))
        live = _live_sell_result(tool_results)
        if live and live.get("crop") in SUPPORTED_CROPS:
            return _stamp(_live_card(live, message, history, lang, data_source, form))
        crop, origin, rec, focus = _pick_context(tool_results)
        if form and not crop:
            crop = canonical_crop(form.get("crop"))
            origin = canonical_mandi(form.get("origin_mandi"), SUPPORTED_BUY_MANDIS) or origin
        if not crop or crop not in SUPPORTED_CROPS:
            return None
        origin = origin if origin in SUPPORTED_BUY_MANDIS else DEFAULT_BUY_MANDI
        if not focus:  # "aur Delhi mein?": the sell mandi the farmer named
            focus = next((m for m in find_mandis(message or "") if m not in SUPPORTED_BUY_MANDIS), None)
        if rec is None:
            rec = tool_get_recommendations(crop, origin)
        if not isinstance(rec, dict) or "error" in rec or not rec.get("options"):
            return None

        qty = None
        if form and form.get("quantity_qtl"):
            qty = float(form["quantity_qtl"])
        if not qty:
            qty = _quantity_from(message, history)

        origin = rec.get("origin_mandi") or origin
        opts = sorted(rec["options"], key=lambda o: o["net_profit_per_qtl"], reverse=True)
        opts = [o for o in opts if o.get("sell_at") in SUPPORTED_MANDIS]
        if not opts:
            return None
        top3 = [_option_row(o, lang, qty) for o in opts[:3]]
        best = top3[0]
        for i, r in enumerate(top3):
            r["is_best"] = i == 0
            r["is_focus"] = r["mandi"] == focus

        card = {
            "type": "recommendation",
            "crop": crop,
            "crop_label": local_name(crop, lang),
            "quantity_qtl": qty,
            "origin": origin,
            "origin_label": local_name(origin, lang),
            "best": best,
            "comparison": top3,
            "data_source": data_source,
            "lang": lang,
        }
        if focus and focus != best["mandi"]:
            f = next((r for r in top3 if r["mandi"] == focus), None)
            if f is None:
                o = next((o for o in opts if o["sell_at"] == focus), None)
                f = _option_row(o, lang, qty) if o else None
            if f:
                card["focus"] = f

        bt = rec.get("best_time_to_sell")
        if bt and bt.get("advice"):
            card["best_time"] = {
                "advice": bt["advice"],
                "advice_label": translate_advice(bt["advice"], lang),
                "date": bt.get("best_sell_date") or "",
                "mandi": bt.get("best_sell_mandi") or "",
                "mandi_label": local_name(bt.get("best_sell_mandi") or "", lang),
            }

        sl = local_sale(rec)
        if sl:
            # Every trip loses money after costs: the card leads with "sell locally". The local
            # price is stored as net_profit_per_qtl so the browser's quantity stepper can total it.
            card["sell_local"] = {
                "mandi": sl["mandi"], "label": local_name(sl["mandi"], lang),
                "price": sl["price_rs_qtl"], "price_inr": _money(sl["price_rs_qtl"]),
                "net_profit_per_qtl": sl["price_rs_qtl"], "net_profit_per_qtl_inr": _money(sl["price_rs_qtl"]),
            }
            if qty:
                total = round(sl["price_rs_qtl"] * qty, 2)
                card["sell_local"]["total_profit"] = total
                card["sell_local"]["total_profit_inr"] = _money(total)

        local = tool_get_mandi_comparison(crop, origin)
        if isinstance(local, dict) and "error" not in local and local.get("current_price_rs_qtl") is not None:
            card["local"] = {
                "mandi": origin,
                "label": local_name(origin, lang),
                "current_price": local["current_price_rs_qtl"],
                "current_price_inr": _money(local["current_price_rs_qtl"]),
            }
            if local.get("forecast_price_rs_qtl") is not None:
                card["local"]["forecast_price"] = local["forecast_price_rs_qtl"]
                card["local"]["forecast_price_inr"] = _money(local["forecast_price_rs_qtl"])

        timing = _timing_section(crop, origin, qty, lang)
        if timing:
            card["timing"] = timing
        card["summary"] = _summary(card, lang)
        return _stamp(card)
    except Exception as e:  # a card is a bonus: never let it break the reply
        logging.exception(f"build_card failed: {e}")
        return None
