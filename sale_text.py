"""
sale_text.py
============
Words for the selling answers of sell_advisor.py / cost_model.py (2026-12-03), shared by the chat reply
(farmer_answers.py) and the "sale" card (chat_cards.py), so both say the same thing.

Shape of every answer: ONE recommendation with the money amount and the local option in the first line,
then ONE "why" line. Every number is copied from the tool result (sell_advisor / cost_model); the only
arithmetic here is a difference of two totals the tool already gave.
"""

from __future__ import annotations

from chat_scope import fmt_inr, local_name
from lang_data import t


def money(v) -> str:
    v = round(float(v), 2)
    return fmt_inr(v, 0 if v == int(v) else 2)


def rs(v) -> str:
    """Whole rupees for totals ("about Rs 2,52,714")."""
    return fmt_inr(round(float(v)), 0)


def qty_text(q, lang) -> str:
    return t(lang, "qty", q=f"{float(q):g}")


def days_text(n, lang) -> str:
    return t(lang, "days", n=n)


def place(o: dict, lang: str) -> str:
    """'Rayya APMC (Amritsar)' for a market in the farmer's district, else the mandi's name."""
    if not o:
        return ""
    if o.get("kind") == "local" and o.get("market"):
        return t(lang, "ls_place", market=o["market"], district=local_name(o["mandi"], lang))
    return local_name(o.get("mandi") or "", lang)


def vehicles(plan: dict, lang: str) -> str:
    parts = [t(lang, "sa_veh_n", n=v["count"], name=t(lang, "veh_" + v["vehicle"]), cap=v["capacity_qtl"])
             for v in (plan or {}).get("vehicles") or []]
    return " + ".join(parts)


def _date(iso, lang) -> str:
    import nearest_mandi
    return nearest_mandi.fmt_date(iso, lang) if iso else ""


def local_line(res: dict, lang: str) -> str:
    """'Locally: Rs W (Rs w/qtl) at <market>.' (always shown, also when the local price is old or missing)."""
    loc = res.get("local")
    origin = local_name(res.get("origin_mandi") or "", lang)
    if loc:
        return t(lang, "sa_local", total=rs(loc["net_total_rs"]), net=money(loc["net_rs_qtl"]), place=place(loc, lang))
    old = res.get("local_last_reported")
    if old:
        return t(lang, "sa_local_old", origin=origin, price=money(old["price_rs_qtl"]), market=old["market"],
                 date=_date(old["date"], lang))
    return t(lang, "sa_local_none", origin=origin)


def best_lines(res: dict, lang: str) -> dict:
    """{head, why} for tool_get_best_sale; {} if there is no option with a recent price."""
    best, loc = res.get("best"), res.get("local")
    if not best:
        return {}
    q = qty_text(res["quantity_qtl"], lang)
    key = "sa_best_local" if best["kind"] == "local" else "sa_best"
    head = t(lang, key, place=place(best, lang), total=rs(best["net_total_rs"]), net=money(best["net_rs_qtl"]), qty=q)
    head += " " + local_line(res, lang)
    if best["kind"] == "local":
        other = next((o for o in res.get("options") or [] if o["kind"] != "local"), None)
        why = (t(lang, "sa_why_local", place=place(other, lang), amt=rs(best["net_total_rs"] - other["net_total_rs"]))
               if other else t(lang, "sa_why_only_local", origin=local_name(res["origin_mandi"], lang)))
    else:
        common = dict(price=money(best["price_rs_qtl"]), date=_date(best.get("date"), lang), km=f"{best['distance_km']:g}",
                      veh=vehicles(best["vehicle_plan"], lang), cost=money(best["cost_rs_qtl"]))
        if loc:
            why = t(lang, "sa_why_trip", gain=rs(best["net_total_rs"] - loc["net_total_rs"]), **common)
        else:
            why = t(lang, "sa_why_trip_nolocal", **common)
    return {"head": head, "why": why}


def _err(res):
    e = res.get("model_error") or {}
    return f"{e['mape_pct']:g}" if e.get("mape_pct") is not None else "?"


def _range(res, lang):
    r = res.get("price_range_rs_qtl")
    return (money(r[0]), money(r[1])) if r else ("?", "?")


def wait_lines(res: dict, lang: str) -> dict:
    """{head, why} for tool_get_sell_or_wait; {} when there is no price at all."""
    now, wait = res.get("today"), res.get("wait")
    if not now:
        return {}
    d = days_text(res["days"], lang)
    q = qty_text(res["quantity_qtl"], lang)
    loc = " " + local_line(res, lang)
    if res.get("decision") == "wait":
        lo, hi = _range(res, lang)
        head = t(lang, "sa_wait", days=d, total=rs(wait["net_total_rs"]), net=money(wait["net_rs_qtl"]),
                 place=place(wait, lang), gain=rs(res["gain_rs"]), now=rs(now["net_total_rs"]), qty=q) + loc
        why = t(lang, "sa_wait_why", mape=_err(res), lo=lo, hi=hi, hold=money(wait["holding_rs_qtl"]),
                loss=money(wait["storage_loss_rs_qtl"]))
        return {"head": head, "why": why}
    head = t(lang, "sa_now", place=place(now, lang), total=rs(now["net_total_rs"]), net=money(now["net_rs_qtl"]),
             qty=q) + loc
    reason = res.get("reason")
    if reason == "no_forecast":
        why = t(lang, "sa_why_nofc", fc=days_text(res.get("forecast_days_available", 3), lang), days=d,
                rise=money(res["break_even_rise_rs_qtl"]), total=rs(res["wait_cost_total_rs"]))
    elif reason == "gain_within_error":
        lo, hi = _range(res, lang)
        why = t(lang, "sa_why_err", days=d, gain=rs(res["gain_rs"]), price=money(wait["price_rs_qtl"]),
                mape=_err(res), lo=lo, hi=hi)
    else:
        why = t(lang, "sa_why_loss", days=d, loss=rs(abs(res["gain_rs"])), price=money(wait["price_rs_qtl"]),
                mape=_err(res))
    return {"head": head, "why": why}


def split_lines(res: dict, lang: str) -> dict:
    """{head, why} for tool_get_split_sale."""
    plans = res.get("plans") or {}
    if not plans:
        return {}
    d = days_text(res["days"], lang)
    pick = res.get("decision") or "all_now"
    p = plans[pick]
    if pick == "half_half":
        head = t(lang, "sa_split_half", days=d, total=rs(p["total_rs"]), now=rs(p["now"]["net_total_rs"]),
                 now_place=place(p["now"], lang), later=rs(p["later"]["net_total_rs"]), later_place=place(p["later"], lang))
    elif pick == "all_later":
        head = t(lang, "sa_split_later", days=d, total=rs(p["total_rs"]), place=place(p["later"], lang))
    else:
        head = t(lang, "sa_split_now", qty=qty_text(res["quantity_qtl"], lang), place=place(p["now"], lang),
                 total=rs(p["total_rs"]))
    head += " " + local_line(res, lang)
    if not res.get("forecast_available"):
        return {"head": head, "why": t(lang, "sa_split_nofc", fc=days_text(3, lang), days=d)}
    items = [t(lang, "sa_split_all_now", amt=rs(plans["all_now"]["total_rs"]))]
    if "half_half" in plans:
        items.append(t(lang, "sa_split_hh", amt=rs(plans["half_half"]["total_rs"])))
    if "all_later" in plans:
        items.append(t(lang, "sa_split_al", days=d, amt=rs(plans["all_later"]["total_rs"])))
    rows = " · ".join(items)
    if pick == "all_now":
        best_alt = max((plans[k] for k in plans if k != "all_now"), key=lambda x: x["gain_vs_all_now_rs"])
        key = "sa_split_why_now_err" if best_alt["gain_vs_all_now_rs"] > 0 else "sa_split_why_now_loss"
        why = t(lang, key, rows=rows, mape=_err(res), risk=rs(best_alt["risk_rs"]))
    else:
        why = t(lang, "sa_split_why_wait", rows=rows, mape=_err(res), gain=rs(p["gain_vs_all_now_rs"]),
                risk=rs(p["risk_rs"]))
    return {"head": head, "why": why}


def weather_line(alert: dict | None, crop: str, origin: str, lang: str) -> str:
    if not alert:
        return ""
    return t(lang, "sa_rain", origin=local_name(origin, lang), crop=local_name(crop, lang),
             prob=alert.get("max_prob_pct", 0))


def quote_lines(q: dict, lang: str, qty_given: bool = True) -> dict:
    """{head, why} for cost_model.tool_transport_quote."""
    head = t(lang, "tq_head", origin=local_name(q["from_mandi"], lang), mandi=local_name(q["to_mandi"], lang),
             km=q["distance_km"], qty=qty_text(q["quantity_qtl"], lang), total=rs(q["freight_total_rs"]),
             per=money(q["freight_rs_qtl"]), veh=vehicles(q["vehicle_plan"], lang))
    return {"head": head, "why": assume_line(q, lang)}


def assume_line(q: dict, lang: str) -> str:
    return t(lang, "tq_assume", rate=f"{q['freight_rate_rs_per_qtl_km']:g}", billed=f"{q['vehicle_plan']['billed_qtl']:g}")
