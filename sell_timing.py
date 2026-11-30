"""
sell_timing.py
==============
"Sell today or wait?" for the AgriBot chat: net profit per quintal if the farmer
sells today, in 3 days or in 7 days, built on the best_time_to_sell results.

Data (read-only, from results/ written by main.py):
  * table_best_time_to_sell.csv    : the pipeline's best day (1..7) for crop + origin,
                                     its sell mandi, expected price and net profit.
                                     Missing row -> {"error"} and the card hides the section.
  * table_multi_mandi_comparison.csv: current price and 3-day forecast at each sell mandi.
  * arbitrage_recommendation_latest.csv: road distance origin -> sell mandi (no network).

Rules (same as best_time_to_sell.py, which is imported, never edited):
  * net profit = profit_calculator.calculate_net_profit(buy price at origin, price at
    the sell mandi, distance, days_held = transit days + extra wait days)
  * "day d" waits d-1 extra days (day 1 = sell now), the best over the sell mandis counts
  * the pipeline's own result is used for its best day; the other horizons are computed
    the same way from the prices that are saved: today = current price (no wait),
    +3 days = 3-day forecast. The 7-day forecast is not saved by the pipeline, so the
    +7 row is only there when 7 days is the pipeline's best day.

No LLM, no network. Every number comes from the CSVs and profit_calculator.
"""

import logging
from datetime import date, timedelta


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def tool_get_sell_timing(crop: str, origin_mandi: str = "Amritsar") -> dict:
    from chat_engine import _read_csv
    from chat_scope import SUPPORTED_SELL_MANDIS, get_data_source

    crop = (crop or "").strip().title()
    origin = (origin_mandi or "Amritsar").strip().title()

    timing = next((r for r in _read_csv("table_best_time_to_sell.csv")
                   if r.get("crop", "").strip() == crop and r.get("buy_at", "").strip() == origin), None)
    if not timing:
        return {"error": f"No best-time-to-sell result for {crop} from {origin}."}
    best_day = int(_f(timing.get("days_ahead")) or 1)
    buy = _f(timing.get("buy_price"))
    best_profit = _f(timing.get("expected_profit"))
    if buy is None or best_profit is None:
        return {"error": "best-time-to-sell row is incomplete."}

    try:
        best_date = date.fromisoformat(str(timing.get("best_sell_date", "")).strip())
        base = best_date - timedelta(days=best_day)
    except ValueError:
        best_date = base = None

    dist = {}
    for r in _read_csv("arbitrage_recommendation_latest.csv"):
        if r.get("crop", "").strip() == crop and r.get("buy_at", "").strip() == origin:
            d = _f(r.get("distance_km"))
            if d is not None and r.get("sell_at") in SUPPORTED_SELL_MANDIS:
                dist[r["sell_at"]] = d
    prices = {r.get("mandi", "").strip(): r for r in _read_csv("table_multi_mandi_comparison.csv")
              if r.get("crop", "").strip() == crop}

    def computed(price_key: str, wait_extra: int):
        """Best net profit over the sell mandis for one price column (best_time_to_sell rule)."""
        try:
            from profit_calculator import transit_days_for_distance
            from crop_costs import calculate_net_profit
        except ImportError:
            return None
        best = None
        for mandi, km in dist.items():
            price = _f((prices.get(mandi) or {}).get(price_key))
            if price is None:
                continue
            res = calculate_net_profit(crop, origin, mandi, buy, price, distance_km=km,
                                       days_held=transit_days_for_distance(km) + wait_extra)
            if best is None or res["net_profit_per_qtl"] > best["net_profit_per_qtl"]:
                best = {"sell_at": mandi, "sell_price_rs_qtl": round(price, 2),
                        "net_profit_per_qtl": res["net_profit_per_qtl"], "source": "computed"}
        return best

    from_csv = {"sell_at": timing.get("best_sell_mandi", ""),
                "sell_price_rs_qtl": _f(timing.get("expected_price")),
                "net_profit_per_qtl": round(best_profit, 2), "source": "best_time_to_sell"}

    rows = []
    for key, days, csv_day, col, wait in (("today", 0, 1, "current_price", 0),
                                          ("d3", 3, 3, "forecast_price", 2),
                                          ("d7", 7, 7, None, 6)):
        if best_day == csv_day:
            row = dict(from_csv)
        elif col:
            row = computed(col, wait)
        else:
            row = None  # the 7-day forecast is not saved by the pipeline
        if row:
            rows.append({"key": key, "days_ahead": days, "is_best": best_day == csv_day, **row})
    if best_day not in (1, 3, 7):
        rows.append({"key": "best", "days_ahead": best_day, "is_best": True, **from_csv})
        rows.sort(key=lambda r: r["days_ahead"])
    for r in rows:
        r["date"] = (best_date.isoformat() if r["is_best"] and best_date else "")

    return {
        "crop": crop,
        "origin_mandi": origin,
        "buy_price_rs_qtl": round(buy, 2),
        "advice": timing.get("advice", ""),
        "best_days_ahead": best_day,
        "best_sell_date": best_date.isoformat() if best_date else "",
        "base_date": base.isoformat() if base else "",
        "rows": rows,
        "data_source": get_data_source(),
        "note": ("Net profit per quintal by when you sell. 'best_time_to_sell' rows are the pipeline's "
                 "result; 'computed' rows use the same formula on saved prices (today = current price, "
                 "+3 days = 3-day forecast). Predictions, demo data if data_source is synthetic."),
    }


def timing_lines(res: dict, lang: str, money) -> list:
    """Reply lines for the offline bot (all numbers from res)."""
    from chat_scope import local_name
    from lang_data import t
    try:
        if not res or "error" in res or not res.get("rows"):
            return []
        label = t(lang, "tm_demo" if res.get("data_source") == "synthetic" else "tm_model")
        out = [t(lang, "tm_head", label=label)]
        # Net here is the gain over selling at the origin mandi: all negative = sell locally.
        all_loss = all(float(r["net_profit_per_qtl"]) < 0 for r in res["rows"])
        for r in res["rows"]:
            when = t(lang, "tm_today") if r["days_ahead"] == 0 else t(lang, "tm_in", n=r["days_ahead"])
            v = r["net_profit_per_qtl"]
            out.append(t(lang, "tm_line", when=when, mandi=local_name(r["sell_at"], lang),
                         pword=t(lang, "profit" if v >= 0 else "loss"), amt=money(abs(v)),
                         tag=t(lang, "tm_best_tag") if r["is_best"] and not all_loss else ""))
        if all_loss:
            out.append(t(lang, "tm_all_loss", origin=local_name(res.get("origin_mandi", ""), lang)))
        return out
    except Exception as e:  # never break a reply over this section
        logging.warning(f"timing lines skipped: {e}")
        return []
