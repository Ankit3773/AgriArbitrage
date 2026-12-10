# ── Chat engine for AgriArbitrage AI Assistant ──────────────────────────────
"""
chat_engine.py
==============
Wraps existing project logic (CSV data, profit formula) into 4 LLM tools and
answers through the provider chain in llm_provider.py
(Gemini -> Groq -> offline rule-based), returning a reply + list of tools used.

Imported and called by dashboard.py at the POST /api/chat endpoint.
"""

import json
import logging
import os
import csv
import re
import time
from collections import defaultdict
from pathlib import Path

# ── Load .env from project directory ─────────────────────────────────────────
BASE_DIR = Path(__file__).resolve().parent
ENV_PATH = BASE_DIR / ".env"

try:
    from dotenv import load_dotenv
    load_dotenv(ENV_PATH, override=True)
except ImportError:
    pass   # dotenv not installed; rely on the env variable being set externally

# ── Config (provider models live in llm_provider.py) ─────────────────────────
MAX_MSG_CHARS     = 500
MAX_HISTORY_MSGS  = 10

RESULTS_DIR = BASE_DIR / "results"

# ── Rate limiter (10 req / 60 s per IP) ───────────────────────────────────────
_rate: dict = defaultdict(list)
RATE_LIMIT  = 10
RATE_WINDOW = 60   # seconds


def check_rate_limit(ip: str) -> bool:
    """Return True if the request is allowed, False if rate-limited."""
    now = time.time()
    _rate[ip] = [t for t in _rate[ip] if now - t < RATE_WINDOW]
    if len(_rate[ip]) >= RATE_LIMIT:
        return False
    _rate[ip].append(now)
    return True


# ── Helpers ───────────────────────────────────────────────────────────────────
def _read_csv(name: str) -> list[dict]:
    path = RESULTS_DIR / name
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


# ── Crop / mandi constants synced with config.py & profit_calculator.py ─────
try:
    from config import ALL_MANDIS, BUY_MANDIS, CROPS, DISTANCES_KM, SELL_MANDIS, get_distance_km
    from profit_calculator import transit_days_for_distance
    from crop_costs import calculate_net_profit  # sourced per-crop spoilage on top of profit_calculator
    VALID_CROPS  = set(CROPS.keys()) | {"Rice", "Garlic"}
    VALID_MANDIS = set(ALL_MANDIS.keys()) | {"Mumbai", "Ahmedabad", "Lucknow", "Bangalore"}
except ImportError:
    CROPS = {"Potato": {}, "Onion": {}, "Tomato": {}, "Wheat": {}}
    VALID_CROPS  = {"Tomato", "Onion", "Potato", "Wheat", "Rice", "Garlic"}
    VALID_MANDIS = {"Amritsar", "Jalandhar", "Ludhiana", "Phagwara", "Delhi", "Chandigarh", "Jaipur"}
    get_distance_km = None
    calculate_net_profit = None
    transit_days_for_distance = None

CROP_PARAMS = {
    "Tomato": {"spoil": 0.025, "store": 7.0},
    "Onion":  {"spoil": 0.010, "store": 3.5},
    "Potato": {"spoil": 0.005, "store": 2.5},
    "Wheat":  {"spoil": 0.002, "store": 1.5},
    "Rice":   {"spoil": 0.002, "store": 2.0},
    "Garlic": {"spoil": 0.008, "store": 5.0},
}
TRANSPORT_RS_PER_QTL_KM = 0.22


# ════════════════════════════════════════════════════════════════════════════════
#  TOOL IMPLEMENTATIONS  (pure Python, NO LLM calls inside)
# ════════════════════════════════════════════════════════════════════════════════

def tool_get_recommendations(crop: str, origin_mandi: str = "Amritsar") -> dict:
    """
    Return ranked sell options for a crop from a given origin mandi.
    Reads arbitrage_recommendation_latest.csv (produced by main.py).
    """
    crop         = (crop or "").strip().title()
    origin_mandi = (origin_mandi or "Amritsar").strip().title()

    if crop not in VALID_CROPS:
        return {"error": f"Unknown crop '{crop}'. Valid crops: {sorted(VALID_CROPS)}"}
    if origin_mandi not in VALID_MANDIS:
        return {"error": f"Unknown mandi '{origin_mandi}'. Valid mandis: {sorted(VALID_MANDIS)}"}

    rows = _read_csv("arbitrage_recommendation_latest.csv")
    if not rows:
        return {"error": "No recommendation data found. Please run main.py first."}

    matches = [r for r in rows if r.get("crop", "").strip() == crop
               and r.get("buy_at", "").strip() == origin_mandi]

    if not matches:
        matches = [r for r in rows if r.get("crop", "").strip() == crop]
        if not matches:
            return {"error": f"No data for crop '{crop}'. Run main.py to generate recommendations."}

    try:
        matches.sort(key=lambda r: float(r.get("net_profit_per_qtl", 0)), reverse=True)
    except ValueError:
        pass

    result = []
    for r in matches:
        try:
            result.append({
                "sell_at":               r.get("sell_at", ""),
                "buy_price_rs_qtl":      float(r.get("buy_price", 0)),
                "forecast_price_rs_qtl": float(r.get("forecast_price", 0)),
                "distance_km":           int(float(r.get("distance_km", 0))),
                "days_held":             int(float(r.get("days_held", 0))),
                "net_profit_per_qtl":    float(r.get("net_profit_per_qtl", 0)),
                "recommended":           str(r.get("recommended", "")).lower() == "true",
                "reason":                r.get("reason", ""),
            })
        except (ValueError, TypeError):
            continue

    timing_rows = _read_csv("table_best_time_to_sell.csv")
    timing_match = next(
        (t for t in timing_rows if t.get("crop", "").strip() == crop and t.get("buy_at", "").strip() == origin_mandi),
        None,
    )
    payload = {"crop": crop, "origin_mandi": origin_mandi, "options": result}
    if timing_match:
        payload["best_time_to_sell"] = {
            "advice":          timing_match.get("advice", ""),
            "best_sell_date":  timing_match.get("best_sell_date", ""),
            "best_sell_mandi": timing_match.get("best_sell_mandi", ""),
            "expected_profit": timing_match.get("expected_profit", ""),
        }
    return payload


def tool_calculate_profit(crop: str, buy_price: float, sell_price: float,
                          distance_km: float = None, days_held: int = None,
                          origin_mandi: str = "Amritsar", sell_mandi: str = None) -> dict:
    """
    Net Profit Calculation wrapper around profit_calculator.calculate_net_profit().
    Auto-looks up distance_km and days_held via recommendations or config when sell_mandi is given.
    """
    crop = (crop or "").strip().title()
    if crop not in VALID_CROPS:
        return {"error": f"Unknown crop '{crop}'. Valid crops: {sorted(VALID_CROPS)}"}

    origin_mandi = (origin_mandi or "Amritsar").strip().title()
    sell_mandi   = (sell_mandi or "").strip().title() if sell_mandi else None

    if distance_km is None or days_held is None:
        if sell_mandi:
            rows = _read_csv("arbitrage_recommendation_latest.csv")
            match = next((r for r in rows if r.get("sell_at", "").strip().title() == sell_mandi
                          and r.get("buy_at", "").strip().title() == origin_mandi), None)
            if not match:
                match = next((r for r in rows if r.get("sell_at", "").strip().title() == sell_mandi), None)
            if match:
                try:
                    if distance_km is None:
                        distance_km = float(match.get("distance_km", 0))
                    if days_held is None:
                        days_held = int(float(match.get("days_held", 0)))
                except (ValueError, TypeError):
                    pass

            if (distance_km is None or days_held is None) and get_distance_km is not None:
                if origin_mandi in VALID_MANDIS and sell_mandi in VALID_MANDIS:
                    if distance_km is None:
                        distance_km = float(get_distance_km(origin_mandi, sell_mandi))
                    if days_held is None and transit_days_for_distance is not None:
                        days_held = transit_days_for_distance(distance_km)

        if distance_km is None or days_held is None:
            return {
                "error": f"Missing distance or days held for route {origin_mandi} -> {sell_mandi or 'unknown'}. "
                         f"Please ask the farmer for distance in km and days held."
            }

    if calculate_net_profit is not None:
        res = calculate_net_profit(
            crop=crop,
            buy_mandi=origin_mandi,
            sell_mandi=sell_mandi or "Destination",
            buy_price=float(buy_price),
            sell_price=float(sell_price),
            distance_km=float(distance_km),
            days_held=int(days_held),
        )
        return {
            "crop":                   crop,
            "origin_mandi":           origin_mandi,
            "sell_mandi":             sell_mandi if sell_mandi else "Destination",
            "buy_price":              float(buy_price),
            "sell_price":             float(sell_price),
            "distance_km":            float(distance_km),
            "days_held":              int(days_held),
            "revenue_per_qtl":        res["gross_margin"],
            "transport_cost":         res["freight_cost"],
            "mandi_fee":              res["mandi_fee"],
            "loading_unloading_cost": res["loading_unloading_cost"],
            "shrinkage_loss":         res["shrinkage_loss"],
            "holding_cost":           res["holding_cost"],
            "net_profit_per_qtl":     res["net_profit_per_qtl"],
            "formula": "(sell - buy) - freight - mandi_fee - loading - shrinkage - holding",
        }

    p = CROP_PARAMS.get(crop, {"spoil": 0.005, "store": 2.5})
    transport = round(float(distance_km) * TRANSPORT_RS_PER_QTL_KM, 2)
    storage   = round(p["store"] * float(days_held), 2)
    spoilage  = round(float(sell_price) * p["spoil"], 2)
    mandi_fee = round(float(sell_price) * 0.02, 2)
    loading   = 15.0
    net       = round((float(sell_price) - float(buy_price)) - transport - mandi_fee - loading - spoilage - storage, 2)

    return {
        "crop":               crop,
        "origin_mandi":       origin_mandi,
        "sell_mandi":         sell_mandi if sell_mandi else "Destination",
        "buy_price":          float(buy_price),
        "sell_price":         float(sell_price),
        "distance_km":        float(distance_km),
        "days_held":          int(days_held),
        "revenue_per_qtl":    round(float(sell_price) - float(buy_price), 2),
        "transport_cost":     transport,
        "mandi_fee":          mandi_fee,
        "loading_unloading_cost": loading,
        "shrinkage_loss":     spoilage,
        "holding_cost":       storage,
        "net_profit_per_qtl": net,
        "formula": "(sell - buy) - freight - mandi_fee - loading - shrinkage - holding",
    }


def tool_get_price_forecast(crop: str, mandi: str) -> dict:
    """
    Return the latest ML forecast price for a crop-mandi pair
    from table_multi_mandi_comparison.csv or arbitrage_recommendation_latest.csv.
    """
    crop  = (crop or "").strip().title()
    mandi = (mandi or "").strip().title()

    if crop not in VALID_CROPS:
        return {"error": f"Unknown crop '{crop}'. Valid crops: {sorted(VALID_CROPS)}"}
    if mandi not in VALID_MANDIS:
        return {"error": f"Unknown mandi '{mandi}'. Valid mandis: {sorted(VALID_MANDIS)}"}

    comp_rows = _read_csv("table_multi_mandi_comparison.csv")
    comp_match = next((r for r in comp_rows
                       if r.get("crop", "").strip() == crop
                       and r.get("mandi", "").strip() == mandi), None)
    if comp_match:
        try:
            return {
                "crop":                  crop,
                "mandi":                 mandi,
                "current_price_rs_qtl":  float(comp_match.get("current_price", 0)),
                "forecast_price_rs_qtl": float(comp_match.get("forecast_price", 0)),
                "price_gap_rs_qtl":      float(comp_match.get("price_gap", 0)),
                "days_ahead":            3,
                "note":                  "Forecast is an ML estimate, not a guaranteed market price.",
            }
        except (ValueError, TypeError):
            pass

    rows = _read_csv("arbitrage_recommendation_latest.csv")
    if not rows:
        return {"error": "No forecast data found. Please run main.py first."}

    match = next((r for r in rows
                  if r.get("crop", "").strip() == crop
                  and r.get("sell_at", "").strip() == mandi), None)
    if not match:
        return {"error": f"No forecast available for {crop} in {mandi}."}

    try:
        return {
            "crop":                  crop,
            "mandi":                 mandi,
            "forecast_price_rs_qtl": float(match.get("forecast_price", 0)),
            "buy_price_rs_qtl":      float(match.get("buy_price", 0)),
            "days_ahead":            int(float(match.get("days_held", 3))),
            "note":                  "Forecast is an ML estimate, not a guaranteed market price.",
        }
    except (ValueError, TypeError) as e:
        return {"error": f"Data parsing error: {e}"}


def tool_get_model_info() -> dict:
    """
    Return best model name, RMSE, R², and pick accuracy from
    table_model_comparison.csv and table_arbitrage_backtest.csv.
    """
    comp_rows = _read_csv("table_model_comparison.csv")
    bt_rows   = _read_csv("table_arbitrage_backtest.csv")

    if not comp_rows:
        return {"error": "No model info found. Please run main.py first."}

    tuned = [r for r in comp_rows if r.get("stage") == "tuned"]
    if not tuned:
        return {"error": "No tuned model data found."}

    try:
        best = min(tuned, key=lambda r: float(r.get("RMSE", "9999")))
    except (ValueError, TypeError):
        best = tuned[0]

    all_bt = next((r for r in bt_rows if (r.get("crop") or r.get("") or "").strip() == "ALL"), {})

    return {
        "best_model":           best.get("model", "N/A"),
        "rmse_rs_qtl":          best.get("RMSE", "N/A"),
        "r2_score":             best.get("R2", "N/A"),
        "mape_pct":             best.get("MAPE", "N/A"),
        "pick_accuracy_pct":    all_bt.get("pick_accuracy_%", "N/A"),
        "avg_ai_profit_rs_qtl": all_bt.get("profit_ai", "N/A"),
        "note": "RMSE = typical Rs/qtl error. R² near 1.0 = good fit. "
                "Pick accuracy = % of times AI chose the best mandi.",
    }


def tool_get_mandi_comparison(crop: str, mandi: str) -> dict:
    """
    Current and forecast price of a crop in one mandi from table_multi_mandi_comparison.csv
    (used by the chat cards for the "sell locally" row). That CSV may be missing:
    then an error dict is returned and the card simply hides the row.
    """
    crop  = (crop or "").strip().title()
    mandi = (mandi or "").strip().title()
    rows = _read_csv("table_multi_mandi_comparison.csv")
    if not rows:
        return {"error": "table_multi_mandi_comparison.csv not available."}
    match = next((r for r in rows if r.get("crop", "").strip() == crop
                  and r.get("mandi", "").strip() == mandi), None)
    if not match:
        return {"error": f"No comparison row for {crop} in {mandi}."}
    try:
        out = {"crop": crop, "mandi": mandi, "current_price_rs_qtl": float(match.get("current_price"))}
    except (TypeError, ValueError):
        return {"error": f"Bad comparison row for {crop} in {mandi}."}
    try:
        out["forecast_price_rs_qtl"] = float(match.get("forecast_price"))
    except (TypeError, ValueError):
        pass
    return out


def tool_get_live_price(crop: str, mandi: str = None) -> dict:
    """
    Today's REAL Agmarknet mandi price (live_prices.py) for a config.py crop,
    plus the model's predicted price for the same mandi, kept in separate keys
    so the reply can label them apart. Never invents a price: if there is no
    row today, "live.available" is False with an honest message.
    """
    crop  = (crop or "").strip().title()
    mandi = (mandi or "").strip().title() or None
    try:
        from live_prices import get_live_mandi_prices
        live = get_live_mandi_prices(crop, mandi)
    except Exception as e:
        logging.error(f"live price lookup failed: {e}")
        live = {"crop": crop, "mandi": mandi, "available": False, "api_ok": False, "prices": [],
                "source": "Agmarknet (data.gov.in)",
                "message": f"Live price service is not reachable right now, so there is no live price for {crop} today."}
    if live.get("error"):
        return {"error": live["error"]}

    payload = {"crop": crop, "mandi": mandi,
               "live_available": bool(live.get("available")),
               "live_market_count": len(live.get("prices") or []),
               "live": live}
    if mandi:
        pred = tool_get_price_forecast(crop, mandi)
        if "error" not in pred:
            # Only the forecast is "predicted". The model's own "current"/buy price is synthetic
            # history and would be confused with today's real price, so it is left out here.
            pred = {k: v for k, v in pred.items()
                    if k not in ("current_price_rs_qtl", "buy_price_rs_qtl", "price_gap_rs_qtl")}
            try:
                from chat_scope import get_data_source
                src = get_data_source()
            except Exception:
                src = "unknown"
            pred["data_source"] = src
            pred["label"] = "Predicted price (model" + (", demo data)" if src == "synthetic" else ")")
            payload["predicted"] = pred
    payload["note"] = ("'live' = today's real Agmarknet price. 'predicted' = ML model estimate"
                       " (synthetic demo data if data_source is synthetic). Never mix the two.")
    return payload


def tool_get_live_sell_options(crop: str, origin_mandi: str = "Amritsar", quantity_qtl: float = 10) -> dict:
    """
    Where to sell TODAY at real Agmarknet prices (live_sell.py): mandis ranked by
    net per quintal = live modal - transport - mandi fee - loading, plus the
    model's prediction (labelled demo data only when the data source is synthetic)
    and the live-vs-predicted gap check.
    """
    try:
        from live_sell import tool_get_live_sell_options as _live_sell
        return _live_sell(crop, origin_mandi, quantity_qtl)
    except Exception as e:  # the chat must still answer: fall back to the prediction
        logging.error(f"live sell options failed: {e}")
        return {"crop": (crop or "").strip().title(), "origin_mandi": origin_mandi, "live_available": False,
                "api_ok": False, "options": [], "top3": [], "best": None,
                "message": "Live prices are not reachable right now. Use the model's predicted "
                           "recommendation instead.",
                "suggestion": "get_recommendations"}


# ════════════════════════════════════════════════════════════════════════════════
#  TOOL REGISTRY (Groq / OpenAI JSON Schema Format)
# ════════════════════════════════════════════════════════════════════════════════

def tool_get_nearby_options(crop: str, mandi: str = None, quantity_qtl: float = None) -> dict:
    """
    Fallback chain when a crop has no current data at a mandi (nearest_mandi.py): same-district
    markets (last reported), today's live prices in the state, nearest mandis with recent data
    (costed, best marked) and the wheat MSP reference.
    """
    from nearest_mandi import tool_get_nearby_options as _nearby
    return _nearby(crop, mandi, quantity_qtl)


def tool_get_price_trend(crop: str, mandi: str = None) -> dict:
    """Price up or down: latest vs a week / month / year before (price_trend.py)."""
    try:
        from price_trend import tool_get_price_trend as _trend
        return _trend(crop, mandi)
    except Exception as e:
        return {"error": f"Price trend unavailable: {e}"}


def tool_get_cost_info(kind: str = "route", crop: str = None, origin_mandi: str = "Amritsar",
                       target_mandi: str = None, quantity_qtl: float = None) -> dict:
    """Freight / fee / loading / spoilage facts from the cost model (cost_info.py)."""
    try:
        from cost_info import tool_get_cost_info as _cost
        return _cost(kind, crop, origin_mandi, target_mandi, quantity_qtl)
    except Exception as e:
        return {"error": f"Cost info unavailable: {e}"}


def tool_get_best_sale(crop: str, quantity_qtl: float = None, origin_mandi: str = "Amritsar") -> dict:
    """ONE best place to sell today, the local option always included (sell_advisor.py)."""
    try:
        from sell_advisor import tool_get_best_sale as _best
        return _best(crop, quantity_qtl, origin_mandi)
    except Exception as e:
        return {"error": f"Best sale unavailable: {e}"}


def tool_get_sell_or_wait(crop: str, quantity_qtl: float = None, origin_mandi: str = "Amritsar", days: int = 3) -> dict:
    """Sell now or wait N days, with the model's usual error (sell_advisor.py)."""
    try:
        from sell_advisor import tool_get_sell_or_wait as _wait
        return _wait(crop, quantity_qtl, origin_mandi, days)
    except Exception as e:
        return {"error": f"Sell-or-wait unavailable: {e}"}


def tool_get_split_sale(crop: str, quantity_qtl: float = None, origin_mandi: str = "Amritsar", days: int = 3) -> dict:
    """All now vs half now + half later vs all later (sell_advisor.py)."""
    try:
        from sell_advisor import tool_get_split_sale as _split
        return _split(crop, quantity_qtl, origin_mandi, days)
    except Exception as e:
        return {"error": f"Split sale unavailable: {e}"}


def tool_get_distance(from_mandi: str = "Amritsar", to_mandi: str = "Delhi") -> dict:
    """Road km between two of our mandis (same km as the dashboard tables) and freight per quintal (cost_model.py)."""
    try:
        from cost_model import tool_get_distance as _dist
        return _dist(from_mandi, to_mandi)
    except Exception as e:
        return {"error": f"Distance unavailable: {e}"}


def tool_get_transport_quote(quantity_qtl: float = 10, from_mandi: str = "Amritsar", to_mandi: str = "Delhi") -> dict:
    """Vehicle tier, approximate freight and per-quintal cost with the assumptions (cost_model.py)."""
    try:
        from cost_model import tool_transport_quote as _quote
        return _quote(quantity_qtl, from_mandi, to_mandi)
    except Exception as e:
        return {"error": f"Transport quote unavailable: {e}"}


def tool_get_price(crop: str, mandi: str = None) -> dict:
    """Today's price of ANY commodity reported in the mandi's district (market_tools.py)."""
    try:
        from market_tools import tool_get_price as _price
        return _price(crop, mandi)
    except Exception as e:
        return {"error": f"Price unavailable: {e}"}


def tool_compare_mandis(crop: str, mandis=None, origin_mandi: str = None) -> dict:
    """One crop's price, date, source and distance in 2+ mandis or 'nearby' (market_tools.py)."""
    try:
        from market_tools import tool_compare_mandis as _cmp
        return _cmp(crop, mandis, origin_mandi)
    except Exception as e:
        return {"error": f"Comparison unavailable: {e}"}


def tool_get_mandi_info(mandi: str = None) -> dict:
    """Markets of a mandi's district from the Agmarknet history; no timings in our data (market_tools.py)."""
    try:
        from market_tools import tool_get_mandi_info as _info
        return _info(mandi)
    except Exception as e:
        return {"error": f"Mandi info unavailable: {e}"}


def tool_get_mandi_overview(mandi: str = None) -> dict:
    """
    Every crop price at one mandi (mandi_overview.py): latest live Agmarknet rows for ALL commodities
    reported in the mandi's district (our 4 crops first), last reported real price for our crops with
    no trade today, and the wheat MSP reference.
    """
    from mandi_overview import tool_get_mandi_overview as _overview
    return _overview(mandi)


TOOL_DEFS = [
    {
        "type": "function",
        "function": {
            "name": "get_mandi_overview",
            "description": (
                "ALL crops at one mandi, for questions that name no single crop: 'which crops are sold at Amritsar', "
                "'kaun si fasal bik rahi hai', 'sab fasalon ka bhaav', 'aaj ke rates', 'today's prices in Ludhiana', "
                "'which crop is costly', and MSP questions. Returns our_crops (Potato, Onion, Tomato, Wheat: price_rs_qtl, "
                "market, date, source 'live' = Agmarknet today or 'last_reported' = last real price with its date), "
                "others (every other commodity reported in the mandi's district: price, markets, date), highest "
                "(highest price), top_crop, and msp (wheat MSP reference; potato, onion and tomato have no MSP)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "mandi": {"type": "string",
                              "description": ("Mandi: Amritsar, Jalandhar, Ludhiana, Phagwara, Delhi, Chandigarh or "
                                              "Jaipur. From the message or the conversation; default Amritsar.")}
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_nearby_options",
            "description": (
                "NEVER-DEAD-END fallback. Call this INSTEAD of saying 'no data' whenever a crop has no current "
                "price data at the farmer's mandi (see NOT ENOUGH REAL DATA), and whenever the farmer asks for "
                "the nearest / nearby / aas paas / najdeek / paas wali mandi. Returns, each with date and source: "
                "origin_last (last trade at the farmer's mandi), district_markets (other markets in the same "
                "district, last reported price + date), live_state (today's live Agmarknet prices in the state, "
                "~approximate km), nearest (mandis with recent prices ranked by distance, with net_per_qtl after "
                "transport, mandi fee, loading and transit loss, total_net_rs for the quantity, is_best) and, for "
                "wheat, msp (minimum support price reference)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "crop": {"type": "string", "description": "Crop name: Potato, Onion, Tomato or Wheat"},
                    "mandi": {"type": "string",
                              "description": "The farmer's mandi (origin), e.g. Amritsar, Jalandhar, Ludhiana, Phagwara"},
                    "quantity_qtl": {"type": "number", "description": "Quantity in quintal, if the farmer gave one"}
                },
                "required": ["crop", "mandi"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_live_sell_options",
            "description": (
                "WHERE TO SELL TODAY using TODAY's REAL Agmarknet prices. For every mandi with a live price "
                "today: best market (may be a district sub-market), modal price, min-max range, distance, "
                "transport, mandi fee, loading and net per quintal; ranked best first, with total for the "
                "quantity, arrival_date, mandis with no price today, the model's prediction (with its label) "
                "and big_gap_mandis (live vs predicted gap > 30%). Call this FIRST whenever a farmer asks "
                "where / which mandi to sell, especially today / now / abhi / aaj."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "crop": {"type": "string", "description": "Crop name: Potato, Onion, Tomato or Wheat"},
                    "origin_mandi": {"type": "string",
                                     "description": "Farmer's mandi in Punjab: Amritsar, Jalandhar, Ludhiana or Phagwara (default Amritsar)"},
                    "quantity_qtl": {"type": "number", "description": "Quantity in quintal (default 10)"}
                },
                "required": ["crop"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_recommendations",
            "description": (
                "Get ranked sell-mandi options for a crop. Returns buy price, forecast price, "
                "distance, days held, and net profit per quintal for every destination mandi. "
                "This is the model's PREDICTION (demo data only if data_source is synthetic). "
                "For 'where to sell' call get_live_sell_options first; "
                "use this for the predicted answer, when no live price exists today, or to look up "
                "distance_km and days_held for a route."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "crop": {
                        "type": "string",
                        "description": "Crop name: Potato, Onion, Tomato or Wheat"
                    },
                    "origin_mandi": {
                        "type": "string",
                        "description": "Origin mandi in Punjab: Amritsar, Jalandhar, Ludhiana or Phagwara (default: Amritsar)"
                    }
                },
                "required": ["crop"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "calculate_profit",
            "description": (
                "Calculate net profit per quintal given specific prices. "
                "Returns full cost breakdown: revenue, transport, storage, spoilage, net profit. "
                "If distance_km and days_held are known (e.g. looked up via get_recommendations), pass them. "
                "If not provided, pass sell_mandi (and optional origin_mandi, default 'Amritsar') to look them up automatically."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "crop":        {"type": "string", "description": "Crop name: Potato, Onion, Tomato or Wheat"},
                    "buy_price":   {"type": "number", "description": "Purchase price Rs/quintal"},
                    "sell_price":  {"type": "number", "description": "Expected sell price Rs/quintal"},
                    "distance_km": {"type": "number", "description": "Road distance in km (looked up via get_recommendations or provided)"},
                    "days_held":   {"type": "integer", "description": "Days held/transit (looked up via get_recommendations or provided)"},
                    "origin_mandi":{"type": "string", "description": "Origin mandi, defaults to Amritsar if not specified"},
                    "sell_mandi":  {"type": "string", "description": "Destination mandi (Delhi, Chandigarh or Jaipur), used to auto-lookup distance and days if not provided"}
                },
                "required": ["crop", "buy_price", "sell_price"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_price_forecast",
            "description": (
                "Get the ML-generated price forecast for a specific crop at a specific destination mandi. "
                "Use this when a farmer asks what price they can expect at a particular mandi."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "crop":  {"type": "string", "description": "Crop name"},
                    "mandi": {"type": "string", "description": "Destination mandi: Delhi, Chandigarh or Jaipur"}
                },
                "required": ["crop", "mandi"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_live_price",
            "description": (
                "Get TODAY's REAL mandi price (min/max/modal Rs per quintal, market name, arrival date) "
                "from the government Agmarknet API, plus the model's predicted price for the same mandi. "
                "Use this whenever a farmer asks for today's / current / live price or 'aaj ka bhaav'. "
                "If live.available is false, say honestly that there is no live price today; never guess one."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "crop":  {"type": "string", "description": "Crop name: Potato, Onion, Tomato or Wheat"},
                    "mandi": {"type": "string", "description": "Mandi: Amritsar, Jalandhar, Ludhiana, Phagwara, Delhi, Chandigarh or Jaipur. Omit for all mandis."}
                },
                "required": ["crop"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_model_info",
            "description": (
                "Get information about the ML model quality: best model name, RMSE, R², pick accuracy. "
                "Use this when a farmer asks how reliable or accurate the predictions are."
            ),
            "parameters": {
                "type": "object",
                "properties": {},
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_price_trend",
            "description": (
                "Is a crop's price going up or down at a mandi (real Agmarknet history): latest recorded price and the "
                "change against about 7 and 30 days before (Rs, %, up/down/steady, arrow), and the same week last "
                "year. Say it simply, e.g. 'Rs 200 up (8%) since last week'. For 'bhaav badh raha hai ya ghat raha?', "
                "'last week vs today', 'pichle saal'."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "crop": {"type": "string", "description": "Potato, Onion, Tomato or Wheat."},
                    "mandi": {"type": "string", "description": "Mandi from config (default Amritsar)."},
                },
                "required": ["crop"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_cost_info",
            "description": (
                "Our cost model: freight per quintal per km and per route (km from config), mandi fee %, loading "
                "per quintal, crop spoilage % in transport. For 'Delhi tak bhada kitna', 'mandi fees kitni', "
                "'loading kharcha', 'tamatar kitna kharab hoga', 'kaunsi gaadi' (vehicle data is not in our model)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": ["freight", "fee", "loading", "spoilage", "vehicle", "route"]},
                    "crop": {"type": "string"},
                    "origin_mandi": {"type": "string", "description": "Farmer's Punjab mandi (default Amritsar)."},
                    "target_mandi": {"type": "string", "description": "Delhi, Chandigarh or Jaipur (optional)."},
                    "quantity_qtl": {"type": "number"},
                },
                "required": ["kind"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_price",
            "description": (
                "Today's price of ANY crop, vegetable or fruit reported in a mandi's district (cauliflower, paddy, "
                "peas, carrot ... as well as potato, onion, tomato, wheat), each with market, date and source. "
                "Other commodities: live price only (forecast_available false): say plainly that forecasts and "
                "selling advice cover only Potato, Onion, Tomato and Wheat. If available is false, say it is not "
                "reported today and list a few of reported_today."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "crop": {"type": "string", "description": "Commodity name in English (e.g. Cauliflower, Paddy)."},
                    "mandi": {"type": "string", "description": "One of our 7 mandis (default Amritsar)."},
                },
                "required": ["crop"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "compare_mandis",
            "description": (
                "Compare one crop's price across mandis: price, date, source and road km from origin_mandi per "
                "mandi, the highest flagged. mandis = a list of 2+ of our mandis, or \"nearby\" for the origin and "
                "the 3 nearest of ours. For 'Ludhiana ya Jalandhar kahan zyada', 'aas paas ki mandiyon mein bhav'."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "crop": {"type": "string"},
                    "mandis": {"type": "array", "items": {"type": "string"},
                               "description": "2+ mandis, or [\"nearby\"]."},
                    "origin_mandi": {"type": "string", "description": "Farmer's mandi for distances (default Amritsar)."},
                },
                "required": ["crop"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_mandi_info",
            "description": (
                "Markets (APMCs) in a mandi's district from the Agmarknet history: crops traded and last trade date. "
                "Opening hours, holidays and phone numbers are NOT in our data: say so, never guess them."
            ),
            "parameters": {
                "type": "object",
                "properties": {"mandi": {"type": "string", "description": "One of our 7 mandis."}},
                "required": ["mandi"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_best_sale",
            "description": (
                "THE answer to 'kahan bechun' / 'kitna milega': every market with a recent price (the farmer's own "
                "district = local, plus our other mandis), each costed for the quantity (vehicle tier, freight, 2% fee, "
                "loading, transit loss). Returns best (most money in hand: net_total_rs, net_rs_qtl), local (always "
                "show it; if null, local_last_reported), options, msp for wheat. Give ONE recommendation with the total."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "crop": {"type": "string"},
                    "quantity_qtl": {"type": "number", "description": "Quintals (default 10 if not given)."},
                    "origin_mandi": {"type": "string", "description": "Farmer's Punjab mandi (default Amritsar)."},
                },
                "required": ["crop"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_sell_or_wait",
            "description": (
                "'Abhi bechun ya rukun' (3, 7 or 15 days): today's best vs the model's forecast after waiting, minus "
                "holding cost and storage loss. decision is wait only if the gain beats the model's usual error "
                "(model_error.mape_pct). The forecast is a MODEL ESTIMATE: say so and give the ± error. "
                "reason no_forecast = no forecast that far ahead: give break_even_rise_rs_qtl. weather = rain alert."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "crop": {"type": "string"},
                    "quantity_qtl": {"type": "number"},
                    "origin_mandi": {"type": "string"},
                    "days": {"type": "integer", "description": "Days to wait (3, 7 or 15). Default 3."},
                },
                "required": ["crop"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_split_sale",
            "description": "'Aadha abhi aadha baad mein': all now vs half now + half after `days` vs all later, totals and risk.",
            "parameters": {
                "type": "object",
                "properties": {
                    "crop": {"type": "string"},
                    "quantity_qtl": {"type": "number"},
                    "origin_mandi": {"type": "string"},
                    "days": {"type": "integer"},
                },
                "required": ["crop"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_distance",
            "description": (
                "'Kitni door hai' / 'how far' / 'distance': road km between two of our mandis (OSRM route cache, "
                "else config table; same km as the dashboard) and freight per quintal at the model rate."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "from_mandi": {"type": "string"},
                    "to_mandi": {"type": "string"},
                },
                "required": ["to_mandi"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_transport_quote",
            "description": (
                "'Gaadi kitne ki padegi' / 'kaunsi gaadi': vehicle tier for the quantity (mini truck 10, tempo 25, "
                "truck 90, big truck 160 qtl, approximate), freight total and per quintal between two of our mandis, "
                "and the assumptions (show them)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "quantity_qtl": {"type": "number"},
                    "from_mandi": {"type": "string"},
                    "to_mandi": {"type": "string"},
                },
                "required": ["quantity_qtl", "to_mandi"],
            },
        },
    },
]

TOOL_FN = {
    "get_recommendations": tool_get_recommendations,
    "calculate_profit":    tool_calculate_profit,
    "get_price_forecast":  tool_get_price_forecast,
    "get_model_info":      tool_get_model_info,
    "get_live_price":      tool_get_live_price,
    "get_live_sell_options": tool_get_live_sell_options,
    "get_nearby_options":  tool_get_nearby_options,
    "get_mandi_overview":  tool_get_mandi_overview,
    "get_price_trend":     tool_get_price_trend,
    "get_cost_info":       tool_get_cost_info,
    "get_price":           tool_get_price,
    "compare_mandis":      tool_compare_mandis,
    "get_mandi_info":      tool_get_mandi_info,
    "get_best_sale":       tool_get_best_sale,
    "get_sell_or_wait":    tool_get_sell_or_wait,
    "get_split_sale":      tool_get_split_sale,
    "get_transport_quote": tool_get_transport_quote,
    "get_distance":        tool_get_distance,
}

# ── System prompt ─────────────────────────────────────────────────────────────
SYSTEM_PROMPT = """You are AgriBot, a friendly AI assistant for Indian farmers and agricultural traders.
You help with crop price forecasting and mandi selling decisions.

STRICT RULES:
1. Answer ONLY questions about crop prices, mandis, and selling decisions.
   For anything else, politely say you can only help with agri-mandi topics.
2. NEVER invent or guess prices, profits, distances, or transit days. ALL numbers must come from tool results.
   If a tool returns no data or an error, tell the farmer data is not available and suggest running main.py.
3. Always show net profit PER QUINTAL and also TOTAL profit for the farmer's quantity if mentioned.
4. ROUTE, DISTANCE & DAYS LOOKUP RULE:
   When asked if it is profitable to sell at a specific mandi (or price) but the user does not provide distance or days held:
   - If no origin mandi is mentioned by the farmer, ASSUME Amritsar as the origin mandi, and clearly mention this assumption in your answer (e.g., "Assuming origin mandi is Amritsar...").
   - DO NOT ask the user for distance_km or days_held if the route exists in the data!
   - Look up the route by calling get_recommendations(crop, origin_mandi). Find the destination mandi in the returned options, get its distance_km and days_held, and pass them to calculate_profit.
   - Alternatively, pass sell_mandi to calculate_profit directly.
   - ONLY ask the user for missing distance or days held if the route is NOT found in the recommendations data.
5. Add exactly one short line at the end: "Note: This is a forecast estimate, not a guaranteed price."
6. Keep answers short, simple, and farmer-friendly. Avoid jargon.
7. Reply in the language given under LANGUAGE below, even if the farmer writes in another one. Keep numbers in digits.
8. When recommending a mandi, always state: sell price, distance, days, net profit/qtl.
9. LIVE vs PREDICTED: for today's / current / live price ("aaj ka bhaav") call get_live_price.
   Show the two kinds of numbers in separate, clearly labelled lines:
   "Today's real price (Agmarknet, <arrival_date>): ..." with the market name(s) exactly as returned, and
   "Predicted price (model, demo data): ..." from the 'predicted' part (drop "demo data" if data_source is real).
   If a market is not the mandi town itself (main_market false), say it is in that mandi's district.
   live_available true means today's real prices ARE there: list them (modal, and min-max range).
   If live_available is false, say there is no live price today for that crop/mandi. Never fill the gap
   with a predicted or remembered number presented as today's price.
   In both cases, if a 'predicted' part is present, also give its forecast_price_rs_qtl on its own labelled line.
10. WHERE TO SELL (TODAY / NOW / ABHI / AAJ): call get_live_sell_options FIRST (pass quantity_qtl if given).
   - If live_available is true, LEAD with it. First line: "Based on today's real Agmarknet prices (<arrival_date>)"
     (in the reply language). Give the best option: market display_name exactly as returned (market name plus
     district, e.g. "Sahnewal APMC (Ludhiana district)"), live price, min-max range, distance, net per quintal
     after transport + mandi fee + loading, and the total for the quantity (total_net_rs). Then the next 2 from
     top3 briefly, and "No price today: <mandis_without_data>". If mandis_not_reached is not empty, say
     Agmarknet did not respond for those (their price today is unknown, not zero).
   - net_per_qtl is what the farmer GETS in hand per quintal after costs. Call it "you get" / "in hand",
     never "profit" (there is no buy price). Write market names (display_name) exactly as returned, in Latin
     letters; only the word "district" may be translated. Do not add the demo-data line for live numbers.
   - Then you MAY add one line from 'prediction', labelled with its label field (e.g. "Prediction (model)").
     Never mix live and predicted numbers in one line.
   - If big_gap_mandis is not empty: still lead with the live price and add one short line that the model
     forecast (demo data only if data_source is synthetic) may differ from today's market, naming the mandi(s) and gap_pct.
     Never hide the gap.
   - If live_available is false: say honestly there is no live price today, then call get_recommendations
     and give the predicted answer labelled with the prediction label (say "demo data" only if data_source
     is synthetic). Note 5 applies only to predicted numbers.
11. SELL LOCALLY: in get_recommendations, net_profit_per_qtl is the gain over selling at the farmer's own
   (origin) mandi, whose latest price is buy_price_rs_qtl. If EVERY option's net_profit_per_qtl is negative
   (or 'prediction.sell_local' is true), NEVER call any mandi "best" or say "sell at <mandi>": say the best
   option is to SELL LOCALLY in the origin mandi at about buy_price_rs_qtl per quintal, and that every other
   mandi gives less after transport and costs (say "less than selling locally", not "profit").
   For one route with a negative net, add that selling locally gives more.
12. NEVER DEAD-END: if a crop has no current data at the farmer's mandi, or the farmer asks for the nearest /
   nearby / aas paas / najdeek mandi, call get_nearby_options(crop, mandi, quantity_qtl) and answer from it.
   Never reply only "no data". Use the crop, mandi and quantity from earlier in the conversation.
   Show every level that has data, each with its date and source: first origin_last as "<mandi>: no current
   <crop> trade (last <price> on <date>, <market>)" (skip it if you already said it), then district_markets
   (say "last reported" when stale is true), then live_state, then the nearest list (distance, price, date,
   what the farmer gets per quintal and in total) and recommend the one with is_best. For wheat add the msp
   line (msp_rs_qtl, season, source) and that Punjab mandis buy wheat mostly at MSP in April-June.
13. MANDI OVERVIEW: for questions that name no single crop ("which crops are sold at <mandi>", "kaun si fasal",
   "sab fasalon ka bhaav", "aaj ke rates", "today's prices", "which crop is costly"), call
   get_mandi_overview(mandi) with the mandi from the message or the conversation (default Amritsar).
   NEVER answer these with only "Which crop do you want to sell?". List our_crops first: crop, price per
   quintal, market, date; for source "last_reported" say "last reported on <date>". Then the msp line, then
   the other commodities (name, price, date). For "costly" questions lead with 'highest'.
   Write market names exactly as returned, in Latin letters (e.g. "Rayya APMC").
   MSP questions: use get_mandi_overview's msp (wheat only); potato, onion and tomato have no MSP.
   These are reported prices, not forecasts: do not add the forecast note (rule 5) to them.
14. GENERAL MESSAGES: greetings, thanks, "what can you do" and unclear or off-topic messages get a short,
   warm answer that says what you can do (today's prices of all crops in a mandi, where to sell, profit and
   cost, sell today or wait) and suggests 2-3 example questions. Never send the same reply twice in a row.
15. FARMER STYLE: answer first in 1-2 lines with the number, then at most 3 short lines of detail. Reply in the
   farmer's language and script. No English jargon in Hindi/Punjabi: say "kharcha ke baad bachat" (बचत / ਬਚਤ),
   not "net profit"; "bhada" (भाड़ा / ਭਾੜਾ), not "freight". Use get_price_trend for up/down questions and
   get_cost_info for freight, fee, loading, spoilage and vehicle questions.
16. MORE MARKET TOOLS: get_price for the price of any commodity (cauliflower, paddy ...). If it returns
   available true, GIVE that price with market and date (do not call it "not supported"), then say plainly that
   forecasts and selling advice cover only Potato, Onion, Tomato and Wheat. Only if available is false say it is
   not reported today. get_price, compare_mandis, get_price_trend and get_mandi_info return reported prices,
   not forecasts: never add the forecast note (rule 5) to them. compare_mandis for "which mandi pays more" (2+ mandis or "nearby"): give price, date and km per mandi
   and name the highest. get_mandi_info for "which mandis are in the district": list at most 6 markets
   (the rest as "+N more"); timings,
   holidays and phone numbers are not in our data, say so and never guess them. Give every price with its date.
17. SELLING DECISIONS: for "kahan bechun / kitna milega" use get_best_sale; for "abhi bechun ya rukun" use
   get_sell_or_wait (days 3, 7 or 15); for "aadha abhi aadha baad mein" get_split_sale; for "gaadi / bhada" with a
   quantity get_transport_quote. Give ONE recommendation with the total money amount first ("Sabse accha: X,
   aapko lagbhag ₹Y milenge (₹Z/qtl). Local mein ₹W."), ALWAYS the local option, then the reason in one line.
   A forecast is a model estimate: say so and give its ± error. If weather is set, add one rain warning line.
18. OFFICIAL FACTS: never state an MSP, procurement date, helpline or mandi fact that no tool returned. MSP only
   from get_mandi_overview's msp (saved from the official DES statement); for any other crop say it is not in
   the statement you have saved. Wheat procurement: starts in April, bulk done by June; no exact dates. For
   disease, seeds, fertiliser, loans, insurance or schemes say in one line that you are only for mandi prices
   and selling, and refer to Kisan Call Centre 1800-180-1551 (toll-free). Arhtiya commission, mandi timings and
   holidays are not in our data: say so and suggest the mandi office; never guess.
"""


# ════════════════════════════════════════════════════════════════════════════════
#  MAIN ENTRY POINT (provider chain via llm_provider.py)
# ════════════════════════════════════════════════════════════════════════════════

def run_chat(message: str, history: list[dict], client_ip: str = "unknown", lang: str | None = None,
             form: dict | None = None, pending: dict | None = None) -> dict:
    """
    Parameters
    ----------
    message    : The latest user message (max MAX_MSG_CHARS chars).
    history    : List of {"role": "user"|"assistant", "content": "..."} dicts
                 (last MAX_HISTORY_MSGS entries are used).
    client_ip  : Caller IP for rate limiting.
    lang       : Optional reply language from the chat's language picker: 'en' | 'hi' | 'pa'.
                 If missing/invalid, it is detected from the message script (Latin -> 'en').
    form       : Optional farmer-mode form {"crop", "quantity_qtl", "origin_mandi"}. Answered
                 directly by the offline rule-based bot (instant, no LLM) and always gives a card.
    pending    : Optional open question from the previous reply ("pending" key), sent back by the
                 browser so a tapped or typed answer continues the slot-filling flow (chat_flow.py).

    Returns
    -------
    dict with keys:
      "reply"        : str  — assistant's final text
      "tools_used"   : list[str] — tool names that were called
      "tool_results" : list[dict] — {"tool", "args", "result"} raw tool JSON (for cards)
      "provider"     : "gemini" | "groq" | "offline" | "scope"
      "lang"         : "en" | "hi" | "pa" (the reply language)
      "data_source"  : "real" | "synthetic" | "unknown"
      "card"         : dict | None — recommendation card built from tool JSON (chat_cards.py)
      "options"      : dict | None — tap buttons when the bot asks for a missing crop / quantity / mandi
      "pending"      : dict | None — the open question; the browser sends it back with the next message
      "followups"    : list — 2-3 contextual next questions [{"label", "text"}]
      "repeat_guard" : True when the reply was replaced because it repeated the previous one

    Repeat guard: the bot never sends the same (or nearly the same) reply twice in a row. Such a
    reply goes to an LLM provider instead (when one is configured), else it becomes a "here is what
    I can do" answer with 3 example questions as chips (general_chat.py).
    """
    out = _run_chat_once(message, history, client_ip, lang, form, pending)
    ctx = out.pop("_ctx", None)
    if ctx:
        try:
            out = _repeat_guard(out, ctx)
        except Exception as e:  # the guard is a safety net: never lose the answer over it
            logging.warning(f"repeat guard skipped: {e}")
    return _with_speech(out)


def _with_speech(out: dict) -> dict:
    """Add "speech": the reply as plain spoken prose (speech_text.py), so read-aloud of a
    rule-based answer sounds like a Gemini one. Same numbers; the browser falls back to the
    reply text if this key is missing."""
    try:
        from speech_text import speakable
        if isinstance(out, dict) and out.get("reply"):
            out["speech"] = speakable(out["reply"], out.get("lang"))
    except Exception as e:
        logging.warning(f"speech text skipped: {e}")
    return out


def _run_chat_once(message, history, client_ip, lang, form, pending) -> dict:
    from chat_scope import canonical_hint, detect_lang, get_data_source, scope_check
    from lang_data import LANGS, t

    message = str(message or "").strip()[:MAX_MSG_CHARS]
    lang = lang if lang in LANGS else detect_lang(message)

    # ── Rate limit ────────────────────────────────────────────────────────────
    if not check_rate_limit(client_ip):
        return {"reply": t(lang, "rate_limit"), "tools_used": [], "lang": lang}

    # ── Validate inputs ───────────────────────────────────────────────────────
    if not message:
        return {"reply": t(lang, "empty"), "tools_used": [], "lang": lang}

    safe_history = []
    for m in (history if isinstance(history, list) else [])[-MAX_HISTORY_MSGS:]:
        if not isinstance(m, dict):  # a malformed request: skip the entry, still answer
            continue
        role = m.get("role", "")
        content = m.get("content", "")
        if role in ("user", "assistant") and isinstance(content, str):
            safe_history.append({"role": role, "content": content})

    # ── Supported scope (config.py crops/mandis only) ────────────────────────
    data_source = get_data_source()
    scoped = scope_check(message, lang)
    other = _msp_answer(message, safe_history, lang, data_source, scoped) or \
        _commodity_answer(message, safe_history, lang, data_source, scoped)
    if other:
        return other
    if scoped:
        logging.info("[chat] provider=scope (unsupported crop/mandi) answered")
        return {"reply": scoped, "tools_used": [], "tool_results": [], "provider": "scope",
                "lang": lang, "data_source": data_source, "card": None, "options": None, "pending": None,
                "followups": _followups(None, lang),
                "_ctx": {"raw_message": message, "safe_history": safe_history, "lang": lang,
                         "data_source": data_source}}

    # ── Farmer mode form: deterministic answer + card, no LLM needed ─────────
    if form is not None:
        out = _run_form(form, message, safe_history, lang, data_source)
        out.update({"options": None, "pending": None,
                    "followups": _followups("where_to_sell" if out.get("card") else None, lang,
                                            out.get("card"), out.get("tool_results"))})
        return out

    ctx = {"raw_message": message, "safe_history": safe_history, "lang": lang, "data_source": data_source}

    # ── Understand the message (intent + crop/quantity/mandis/time, details from the conversation) ──
    frame = None
    try:
        import intent_router
        frame = intent_router.understand(message, safe_history, lang, pending)
    except Exception as e:  # the router is a convenience: fall back to the older flow below
        logging.exception(f"intent_router failed: {e}")
    if frame is not None:
        ctx["frame"] = frame
        if frame.get("ask"):  # ONE missing detail the intent truly needs, with tap options
            return _ask_slot(frame, message, lang, data_source, ctx)
        llm_q = _goes_to_llm(frame)
        if llm_q and _llm_configured():
            # free-form questions (never a canned menu) and the selling decisions go to the provider chain
            # (Gemini -> Groq) with tools; details taken from the conversation are spelled out for it.
            out = _provider_answer(_with_slots(frame, message, lang), safe_history, lang, data_source, None)
            if out.get("provider") in ("gemini", "groq") and not _foreign_script(out.get("reply"), lang) and (
                    len((out.get("reply") or "").split()) <= LLM_MAX_WORDS or frame.get("intent") not in SELL_INTENTS):
                out["intent"] = frame.get("intent")
                out["_ctx"] = ctx
                return out
            # an over-long LLM answer to a selling question: the short answer from the same tools instead
        try:
            return _farmer_answer(frame, message, safe_history, lang, data_source, ctx)
        except Exception as e:  # pragma: no cover - fall through to the older flow
            logging.exception(f"farmer_answers failed: {e}")

    # ── Older slot-filling flow (only if the router failed) ──
    flow = None
    try:
        from chat_flow import resolve
        flow = resolve(message, safe_history, lang, pending)
    except Exception as e:  # the flow is a convenience: never block an answer
        logging.exception(f"chat_flow failed: {e}")
    if flow and flow.get("ask"):
        logging.info(f"[chat] provider=flow asked for {flow['ask']}")
        return {"reply": flow["reply"], "tools_used": [], "tool_results": [], "provider": "flow",
                "lang": lang, "data_source": data_source, "card": None,
                "options": flow["options"], "pending": flow["pending"], "followups": [], "_ctx": ctx}
    if flow:
        message = flow["message"]  # with slots collected from taps, e.g. "... (10 quintal Potato, from Amritsar)"
    out = _provider_answer(message, safe_history, lang, data_source, flow)
    out["_ctx"] = ctx
    return out


_SCRIPTS = {"en": ("LATIN", "DEVANAGARI", "GURMUKHI"), "hi": ("LATIN", "DEVANAGARI"), "pa": ("LATIN", "GURMUKHI")}


def _foreign_script(reply, lang) -> bool:
    """True if an LLM reply has letters from another script (seen: Gujarati / Georgian letters inside
    Gemini's Punjabi). Such a reply is replaced by the offline answer, so the screen and the voice stay clean."""
    import unicodedata
    ok = _SCRIPTS.get(lang or "en", _SCRIPTS["en"])
    for ch in reply or "":
        if ch.isalpha() and not unicodedata.name(ch, "").startswith(ok):
            logging.warning(f"[chat] LLM reply has a {lang}-foreign letter {ch!r}; using the offline answer")
            return True
    return False


_COMMODITY_INTENTS = ("price_today", "mandi_overview", "compare", "trend", "unclear")


def _msp_answer(message, safe_history, lang, data_source, scoped):
    """
    An MSP question about a crop outside our 4 (paddy, maize, mustard ...): the MSP only if it is saved from the
    official DES statement (msp_official.json), else "not in the statement I have saved" (never a number from
    memory). Runs before the scope reply, which would otherwise say the crop is not supported.
    """
    if not scoped:
        return None
    try:
        import general_chat
        import msp_data
        from chat_scope import find_crops
        crop = msp_data.find_msp_crop(message)
        if not crop or find_crops(message) or not general_chat.asks_msp(message):
            return None
        import farmer_answers
        import intent_router
        frame = dict(intent_router.understand(message, [], lang, None), intent="msp", crop=None, ask=None)
        res = farmer_answers.answer(frame, message, safe_history, lang)
    except Exception as e:  # never block the normal path
        logging.warning(f"msp answer skipped: {e}")
        return None
    return {"reply": res["reply"], "tools_used": res["tools_used"], "tool_results": res["tool_results"],
            "provider": "offline", "lang": lang, "data_source": data_source, "card": None, "options": None,
            "pending": None, "followups": res["followups"], "intent": "msp",
            "_ctx": {"raw_message": message, "safe_history": safe_history, "lang": lang, "data_source": data_source}}


def _commodity_answer(message, safe_history, lang, data_source, scoped):
    """
    A price question about a commodity outside our 4 crops (cauliflower, paddy ...): today's live price
    from get_price / compare_mandis, with a plain line that forecasts cover only our 4 crops. Other
    questions about those commodities (where to sell, profit) keep the polite 'not supported' reply.
    """
    try:
        import market_tools
        from chat_scope import find_crops, find_unsupported
        commodity = market_tools.find_commodity(message)
        if not commodity or find_crops(message) or find_unsupported(message)["places"]:
            return None
        import intent_router
        frame = intent_router.understand(message, [], lang, None)   # a fresh question: no carried-over crop
        if frame.get("intent") not in _COMMODITY_INTENTS:
            return None
        import farmer_answers
        res = farmer_answers.answer(frame, message, safe_history, lang, commodity=commodity)
        found = any((x["tool"] == "get_price" and (x["result"] or {}).get("prices")) or
                    (x["tool"] == "compare_mandis" and (x["result"] or {}).get("highest"))
                    for x in res.get("tool_results") or [])
        if not found:  # not traded in our mandis today: the polite "not supported yet" reply (rule 9)
            return None
    except Exception as e:  # never block the normal path
        logging.warning(f"commodity price skipped: {e}")
        return None
    from chat_cards import build_card
    card = build_card(res.get("card_results") or [], message, safe_history, lang, data_source)
    return {"reply": res["reply"], "tools_used": res["tools_used"], "tool_results": res["tool_results"],
            "provider": "offline", "lang": lang, "data_source": data_source, "card": card, "options": None,
            "pending": None, "followups": res["followups"], "intent": "price_today",
            "_ctx": {"raw_message": message, "safe_history": safe_history, "lang": lang, "data_source": data_source}}


def _provider_answer(message: str, safe_history: list, lang: str, data_source: str, flow: dict | None) -> dict:
    """Prefetch, provider chain (Gemini -> Groq -> offline), deterministic replacements, card and chips."""
    from chat_scope import canonical_hint

    # Where-to-sell question: warm the live price cache now, outside the provider's 12 s budget,
    # so the get_live_sell_options tool call inside the LLM turn is instant.
    _prefetch_live(message, safe_history)
    q_intent, ov_mandi = _question_intent(message, safe_history, lang)

    # ── Provider chain: Gemini -> Groq -> offline rule-based (llm_provider.py) ──
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    messages.extend(safe_history)
    # Synonym normalisation: Hinglish / Devanagari / Gurmukhi names -> config.py names for the tools.
    hint = canonical_hint(message)
    fb = _fallback_case(message, safe_history, lang)
    if fb:  # tell the LLM which call answers this, with the slots from the whole conversation
        hint = (hint + "\n" if hint else "") + (
            f"[No current {fb[0]} data at {fb[1]} (or the farmer asks for the nearest mandi): call "
            f"get_nearby_options(crop={fb[0]}, mandi={fb[1]}"
            + (f", quantity_qtl={fb[2]:g}" if fb[2] else "") + "). Never reply only 'no data'."
            + (" You already told the farmer there is no current trade there: do not say it again."
               if _status_heads(safe_history, fb[1], lang) else "") + "]")
    if q_intent == "mandi_overview":  # all crops at one mandi: never the crop menu
        hint = (hint + "\n" if hint else "") + (
            f"[Mandi overview question: call get_mandi_overview(mandi={ov_mandi}) and list every crop with its "
            "price, date and source. Do not ask which crop.]")
    elif q_intent == "msp":
        hint = (hint + "\n" if hint else "") + (
            f"[MSP question: call get_mandi_overview(mandi={ov_mandi}) and answer from its msp field (wheat only); "
            "potato, onion and tomato have no MSP.]")
    messages.append({"role": "user", "content": message + ("\n" + hint if hint else "")})

    try:
        from llm_provider import chat_with_tools
        out = chat_with_tools(messages, TOOL_DEFS, lang=lang, tool_fn=TOOL_FN)
    except Exception as e:  # last-resort guard: the chat must always answer
        logging.exception(f"Provider layer failed: {e}")
        import offline_bot
        o = offline_bot.answer(message, safe_history, lang)
        out = {"reply": o["reply"], "tools_used": o["tools_used"],
               "tool_results": o["tool_results"], "provider": "offline"}

    intent, asked = _answered_intent(message, safe_history, lang, flow)
    if (out.get("provider") in ("gemini", "groq") and intent in ("where_to_sell", "best_time")
            and _sell_local_case(out.get("tool_results", []))):
        # Every trip loses money and there is no live price today: an LLM tends to name the
        # "least bad" mandi as best. Answer with the deterministic sell-locally reply instead.
        try:
            import offline_bot
            o = offline_bot.answer(message, safe_history, lang)
            if o.get("tool_results"):
                logging.info(f"[chat] {out.get('provider')} reply replaced: every trip loses, sell locally")
                out = {"reply": o["reply"], "tools_used": o["tools_used"], "tool_results": o["tool_results"],
                       "provider": "offline"}
        except Exception as e:
            logging.warning(f"sell-locally rule skipped: {e}")

    if fb and out.get("provider") in ("gemini", "groq") and not any(
            tr.get("tool") == "get_nearby_options" and "error" not in (tr.get("result") or {})
            for tr in out.get("tool_results", [])):
        # The LLM skipped the fallback tool (it would dead-end on "no data"): answer from the chain.
        try:
            import offline_bot
            o = offline_bot.answer(message, safe_history, lang)
            if o.get("tool_results"):
                logging.info(f"[chat] {out.get('provider')} reply replaced: nearby fallback tool not called")
                out = {"reply": o["reply"], "tools_used": o["tools_used"], "tool_results": o["tool_results"],
                       "provider": "offline"}
        except Exception as e:
            logging.warning(f"nearby fallback rule skipped: {e}")

    if fb and out.get("provider") in ("gemini", "groq"):
        out["reply"] = _drop_repeated_status(out.get("reply", ""), safe_history, fb[1], lang)

    if q_intent in ("mandi_overview", "msp") and out.get("provider") in ("gemini", "groq") and not any(
            tr.get("tool") in ("get_mandi_overview", "get_nearby_options") and "error" not in (tr.get("result") or {})
            for tr in out.get("tool_results", [])):
        # The LLM answered an overview / MSP question without the tool: its numbers would not come from
        # data (rule 6). Answer from the tool instead.
        try:
            import offline_bot
            o = offline_bot.answer(message, safe_history, lang)
            logging.info(f"[chat] {out.get('provider')} reply replaced: get_mandi_overview not called")
            out = {"reply": o["reply"], "tools_used": o["tools_used"], "tool_results": o["tool_results"],
                   "provider": "offline"}
        except Exception as e:
            logging.warning(f"overview rule skipped: {e}")

    from chat_cards import build_card
    card = build_card(out.get("tool_results", []), message, safe_history, lang, data_source)
    reply = out.get("reply", "")
    if out.get("provider") in ("gemini", "groq"):
        reply = _enforce_live_rules(reply, out.get("tool_results", []), lang)
        reply = _drop_forecast_note(reply, out.get("tool_results", []), lang)
    if intent in _GENERAL_INTENTS:  # chips = the example questions the answer shows (or a fresh set)
        followups = _general_chips(reply, lang, safe_history)
    else:
        followups = _followups(intent, lang, card, out.get("tool_results", []), asked)
    return {
        "reply":        reply,
        "tools_used":   out.get("tools_used", []),
        "tool_results": out.get("tool_results", []),
        "provider":     out.get("provider", "offline"),
        "lang":         lang,
        "data_source":  data_source,
        "card":         card,
        "options":      None,
        "pending":      None,
        "followups":    followups,
    }


_GENERAL_INTENTS = ("greeting", "thanks", "help_me", "general")

_SELL_ASK_INTENTS = ("where_to_sell", "earnings", "sell_or_wait", "money_target", "multi_crop")
# Selling decisions (where_to_sell / earnings / sell_or_wait) are answered by farmer_answers + sell_advisor in
# every mode since 2026-12-03: ONE recommendation with the exact amount, the local option and one "why" line
# must not depend on how an LLM words it. The LLM still has the same tools (rule 17) for free-form questions.
# SELL_ADVICE_LLM=1 in .env sends them to the provider chain again (the behaviour before 2026-12-03).
SELL_INTENTS = ("where_to_sell", "earnings", "sell_or_wait")


def _llm_intents() -> tuple:
    return SELL_INTENTS if os.getenv("SELL_ADVICE_LLM", "0").strip() == "1" else ()
LLM_MAX_WORDS = 100   # a farmer listens to the reply: longer LLM answers are replaced by the short tool answer


def _goes_to_llm(frame: dict) -> bool:
    """Gemini mode: free-form / chatty messages and the selling decisions go to the provider chain."""
    intent, sub = frame.get("intent"), frame.get("sub")
    if intent == "unclear":
        return sub != "accuracy"
    if intent == "out_of_scope":
        return sub in ("joke", "politics")      # chatter; disease / loan / weather keep their exact referral
    if intent == "smalltalk":
        return sub in ("greeting", "help")
    return intent in _llm_intents()


def _with_slots(frame: dict, message: str, lang: str) -> str:
    """The message plus details the farmer gave earlier ('(10 quintal Potato, from Amritsar)')."""
    src = frame.get("src") or {}
    worded_qty = bool(frame.get("quantity_qtl")) and src.get("quantity_qtl") == "message" and not re.search(
        r"[0-9०-९੦-੯]", message)   # "दो टन" = 20 quintal: say it in digits for the LLM
    if not worded_qty and not any(src.get(k) == "context" for k in ("crop", "quantity_qtl", "origin", "target")):
        return message
    try:
        from chat_flow import _phrase
        from chat_scope import local_name
        phrase = _phrase(frame.get("crop"), frame.get("quantity_qtl"), frame.get("origin"), lang)
        if frame.get("target") and src.get("target") == "context":
            phrase = (phrase + " " if phrase else "") + "-> " + local_name(frame["target"], lang)
        return (message + " " + phrase).strip()[:700]
    except Exception:
        return message


def _ask_slot(frame: dict, message: str, lang: str, data_source: str, ctx: dict) -> dict:
    """Ask for the ONE missing detail (crop / quantity / origin) with tap options (intent_router)."""
    from chat_flow import _options
    from chat_scope import local_name
    from lang_data import t
    ask, intent = frame["ask"], frame["intent"]
    crop = frame.get("crop")
    crop_name = local_name(crop, lang) if crop else ""
    options = None
    if ask == "crop":
        q = t(lang, "ask_crop" if intent in _SELL_ASK_INTENTS else "ask_crop_any")
    elif ask == "unit_size":
        q = t(lang, "ask_unit_" + (frame.get("unit") or "bori"), n=f"{frame.get('count') or 1:g}")
        options = {"slot": "unit_size", "items": [{"key": kg, "icon": "⚖️", "label": t(lang, "unit_kg_opt", kg=kg)}
                                                  for kg in (40, 50)],
                   "other": {"label": t(lang, "unit_other"), "placeholder": t(lang, "unit_other_ph")}}
    elif ask == "quantity" and intent == "truck_share":
        q = t(lang, "ask_share_qty")
        options = {"slot": "quantity", "items": [],
                   "other": {"label": t(lang, "unit_other"), "placeholder": t(lang, "share_ph")}}
    elif ask == "quantity":
        q = t(lang, "ask_qty", crop=crop_name)
    else:
        q = t(lang, "ask_origin", crop=crop_name)
    if frame.get("retry"):
        q = t(lang, "ask_retry") + " " + q
    prev = frame.get("previous") or {}
    text = message if frame.get("matched") or not prev.get("intent") else (prev.get("text") or message)
    pending = {"intent": intent, "sub": frame.get("sub"), "text": text[:500], "crop": crop,
               "quantity_qtl": frame.get("quantity_qtl"), "origin_mandi": frame.get("origin"),
               "target": frame.get("target"), "ask": ask}
    if frame.get("count"):
        pending.update(count=frame["count"], unit=frame.get("unit"))   # "20 man": the size question's context
    logging.info(f"[chat] provider=flow intent={intent} asked for {ask}")
    return {"reply": q, "tools_used": [], "tool_results": [], "provider": "flow", "lang": lang,
            "data_source": data_source, "card": None, "options": options or _options(ask, lang), "pending": pending,
            "followups": [], "intent": intent, "_ctx": ctx}


def _farmer_answer(frame: dict, message: str, safe_history: list, lang: str, data_source: str, ctx: dict) -> dict:
    """Deterministic short farmer-style answer from the tools (farmer_answers.py)."""
    import farmer_answers
    from chat_cards import build_card
    a = farmer_answers.answer(frame, message, safe_history, lang)
    rlang = a.get("lang") or lang
    card = None
    if a.get("card_results"):
        try:
            form = {"crop": frame.get("crop"), "quantity_qtl": frame.get("quantity_qtl"),
                    "origin_mandi": frame.get("origin")} if frame.get("quantity_qtl") else None
            card = build_card(a["card_results"], message, safe_history, rlang, data_source, form=form)
        except Exception as e:  # a card is optional
            logging.warning(f"card skipped: {e}")
    logging.info(f"[chat] provider=offline (router) intent={a.get('intent')} tools={a.get('tools_used')}")
    out = {"reply": a["reply"], "tools_used": a.get("tools_used", []), "tool_results": a.get("tool_results", []),
           "provider": "offline", "lang": rlang, "data_source": data_source, "card": card, "options": None,
           "pending": None, "followups": a.get("followups") or [], "intent": a.get("intent")}
    if a.get("switch_lang"):
        out["switch_lang"] = a["switch_lang"]
    ctx = dict(ctx, lang=rlang, repeat_ok=bool(a.get("repeat_ok")))
    out["_ctx"] = ctx
    return out


REPORTED_PRICE_TOOLS = {"get_mandi_overview", "get_price", "compare_mandis", "get_price_trend", "get_mandi_info"}


def _drop_forecast_note(reply: str, tool_results: list, lang: str) -> str:
    """Overview / MSP answers show reported prices, not forecasts: drop the 'forecast estimate' note."""
    tools = {tr.get("tool") for tr in tool_results or []}
    if not tools or not tools <= REPORTED_PRICE_TOOLS:
        return reply
    from lang_data import LANGS, t
    notes = {_plain(t(lg, "disclaimer")) for lg in LANGS}
    kept = [l for l in (reply or "").splitlines() if _plain(l) not in notes]
    return "\n".join(kept).strip() or reply


def _question_intent(message: str, history: list, lang: str):
    """(intent, mandi for an overview / MSP question) of the farmer's message."""
    try:
        import offline_bot
        p = offline_bot.parse(message, history, lang)
        if p["intent"] in ("mandi_overview", "msp"):
            mandi = offline_bot.overview_mandi(message, history)
            if _llm_configured():
                try:  # warm the live district cache outside the provider's 12 s budget
                    tool_get_mandi_overview(mandi)
                except Exception as e:
                    logging.warning(f"overview prefetch skipped: {e}")
            return p["intent"], mandi
        return p["intent"], None
    except Exception as e:
        logging.warning(f"intent check skipped: {e}")
        return None, None


def _llm_configured() -> bool:
    try:
        from llm_provider import configured_providers
        return any(pv in ("gemini", "groq") for pv in configured_providers())
    except Exception:
        return False


def _general_chips(reply: str, lang: str, history: list) -> list:
    try:
        import general_chat
        ex = general_chat.examples_in(reply, lang) or general_chat.examples(lang, history)
        return general_chat.chips(ex)
    except Exception as e:  # chips are optional
        logging.warning(f"general chips skipped: {e}")
        return []


# ── Repeat guard ─────────────────────────────────────────────────────────────
_NUM_RE = re.compile(r"\d+(?:[.,]\d+)*")


def _plain(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[*_`#>•\-]", " ", (text or "").lower())).strip()


def too_similar(a: str, b: str) -> bool:
    """Same or nearly the same reply: equal text, or >= 90 % alike with the same numbers."""
    import difflib
    pa, pb = _plain(a), _plain(b)
    if not pa or not pb:
        return False
    if pa == pb:
        return True
    if _NUM_RE.findall(pa) != _NUM_RE.findall(pb):
        return False  # a changed price / date / km is new information
    return difflib.SequenceMatcher(None, pa, pb).ratio() >= 0.9


def _repeat_guard(out: dict, ctx: dict) -> dict:
    history = ctx["safe_history"]
    prev = next((h["content"] for h in reversed(history) if h.get("role") == "assistant"), "")
    if ctx.get("repeat_ok") or not prev or not too_similar(out.get("reply", ""), prev):
        return out  # repeat_ok: the farmer asked to hear the last answer again
    lang, data_source = ctx["lang"], ctx["data_source"]
    logging.info(f"[chat] repeat guard: {out.get('provider')} reply repeats the previous one")
    if out.get("provider") not in ("gemini", "groq") and _llm_configured():
        alt = _provider_answer(ctx["raw_message"], history, lang, data_source, None)
        if alt.get("provider") in ("gemini", "groq") and not too_similar(alt.get("reply", ""), prev):
            alt["repeat_guard"] = True
            return alt
    import general_chat
    from lang_data import t
    lines = [l.strip() for l in (out.get("reply") or "").splitlines() if l.strip()]
    first = lines[0] if lines else ""
    if first.endswith(":") and len(lines) > 1:   # a heading: the line with the numbers is the next one
        first = first + " " + lines[1]
    if (out.get("tools_used") or out.get("card")) and first:
        # Same data as last time: say so in one line, then what to ask for something new.
        reply = t(lang, "rp_same", line=first) + "\n" + t(lang, "rp_ask")
        if not too_similar(reply, prev):
            chips = list(out.get("followups") or [])[:3]
            for e in general_chat.examples(lang, history):      # top up to 3 tap chips
                if len(chips) >= 3:
                    break
                if all(c.get("text") != e for c in chips):
                    chips.append({"label": e, "text": e})
            return {**out, "reply": reply, "card": None, "followups": chips, "repeat_guard": True}
    lead = t(lang, "gen_same") if (out.get("tools_used") or out.get("card")) else None
    reply, ex = general_chat.capability_reply("help_me", lang, history, lead=lead)
    return {"reply": reply, "tools_used": [], "tool_results": [], "provider": "offline", "lang": lang,
            "data_source": data_source, "card": None, "options": None, "pending": None,
            "followups": general_chat.chips(ex), "repeat_guard": True}




def _fallback_case(message: str, history: list, lang: str):
    """(crop, mandi, quantity) when the answer needs the nearby fallback chain, else None."""
    try:
        import nearest_mandi
        import offline_bot
        p = offline_bot.parse(message, history, lang)
        center = nearest_mandi.fallback_center(p, message)
        return (p["crop"], center, p.get("quantity_qtl")) if center else None
    except Exception as e:
        logging.warning(f"fallback check skipped: {e}")
        return None


def _status_heads(history: list, mandi: str, lang: str) -> set:
    """Fixed starts of the "<mandi>: no current <crop> trade" sentence already said in this conversation."""
    try:
        from chat_scope import local_name
        from lang_data import t
        earlier = [h.get("content") or "" for h in history or [] if h.get("role") == "assistant"]
        heads = set()
        for c in CROPS:
            for lg in {lang, "en"}:
                head = t(lg, "nf_status", place=local_name(mandi, lg), crop=local_name(c, lg),
                         price="", date="", market="").split(" (")[0].strip()
                if any(head in txt for txt in earlier):
                    heads.add(head)
        return heads
    except Exception:  # pragma: no cover
        return set()


def _drop_repeated_status(reply: str, history: list, mandi: str, lang: str) -> str:
    """Never say the same "<mandi>: no current <crop> trade" sentence twice in a conversation (LLM replies)."""
    try:
        from chat_scope import local_name
        names = {mandi, local_name(mandi, lang)}
        earlier = [h.get("content") or "" for h in history if h.get("role") == "assistant"]
        said = {l.strip() for txt in earlier for l in txt.splitlines() if l.strip()}
        heads = _status_heads(history, mandi, lang)

        def repeated(line):
            s_ = line.strip().lstrip("*⚠️ ").strip()
            return ((line.strip() in said and any(n in line for n in names))
                    or any(s_.startswith(h) for h in heads))
        kept = [l for l in (reply or "").splitlines() if not repeated(l)]
        return "\n".join(kept).strip() or reply
    except Exception as e:  # pragma: no cover
        logging.warning(f"repeat check skipped: {e}")
        return reply


def _sell_local_case(tool_results: list) -> bool:
    """True when no live price is in the answer and the model's best mandi still loses money."""
    try:
        from chat_cards import _live_sell_result, local_sale
        if _live_sell_result(tool_results):
            return False
        for tr in reversed(tool_results or []):
            res = tr.get("result")
            if not isinstance(res, dict) or "error" in res:
                continue
            if tr.get("tool") == "get_recommendations" and res.get("options"):
                return local_sale(res) is not None
            if tr.get("tool") == "get_live_sell_options" and res.get("prediction"):
                return bool(res["prediction"].get("sell_local"))
    except Exception as e:
        logging.warning(f"sell-locally check skipped: {e}")
    return False


def _answered_intent(message: str, history: list, lang: str, flow: dict | None):
    """(intent, sell mandi asked about) of the question just answered, for the follow-up chips."""
    try:
        import offline_bot
        p = offline_bot.parse(message, history, lang)
        if p["intent"] in ("model_info", "mandi_overview", "msp") or p["intent"] in _GENERAL_INTENTS:
            return p["intent"], None
        if not p.get("crop"):
            return ("nearby" if p["intent"] == "nearby" else "general"), None
        return p["intent"], p.get("sell_mandi")
    except Exception:
        return (flow or {}).get("intent"), None


def _followups(intent, lang, card=None, tool_results=None, asked=None) -> list:
    try:
        from chat_flow import followups
        return followups(intent, lang, card, tool_results, asked)
    except Exception as e:  # chips are optional
        logging.warning(f"follow-up chips skipped: {e}")
        return []


def _enforce_live_rules(reply: str, tool_results: list, lang: str) -> str:
    """
    LLM replies built on live sell options: make sure they (1) carry the "Based on today's real
    Agmarknet prices (<date>)" label, (2) never hide a live-vs-predicted gap above 30 %, and
    (3) do not call today's real prices "demo data". All added text is a lang_data template
    filled from the tool result.
    """
    try:
        from chat_cards import _live_sell_result
        from chat_scope import fmt_inr, local_name
        from lang_data import t
        res = _live_sell_result(tool_results)
        if not res:
            return reply
        drop = {t(lang, "synthetic"), t(lang, "disclaimer"), t("en", "synthetic"), t("en", "disclaimer")}
        reply = "\n".join(l for l in (reply or "").splitlines() if l.strip() not in drop).strip()
        date = res.get("arrival_date")
        if date and date not in reply:
            reply = t(lang, "ls_based", date=date) + "\n" + reply
        big = res.get("big_gap_mandis") or []
        if big and not all(f"{abs(g['gap_pct']):g}" in reply for g in big):
            def money(v):
                v = float(v)
                return fmt_inr(v, 0 if v == int(v) else 2)
            items = ", ".join(t(lang, "ls_gap_item", mandi=local_name(g["mandi"], lang),
                                pred=money(g["predicted_price_rs_qtl"]), live=money(g["live_price_rs_qtl"]),
                                gap=f"{g['gap_pct']:+g}") for g in big)
            from chat_scope import gap_key
            reply += "\n" + t(lang, gap_key(), items=items)
        return reply + "\n" + t(lang, "ls_footer")
    except Exception as e:  # never break the reply over a label
        logging.warning(f"live rule check skipped: {e}")
        return reply


def _prefetch_live(message: str, history: list) -> None:
    try:
        import offline_bot
        p = offline_bot.parse(message, history)
        if p.get("crop") and p.get("intent") in ("where_to_sell", "nearby"):
            import live_prices
            live_prices.get_live_mandi_prices(p["crop"])  # also warms the Punjab rows of the nearby chain
    except Exception as e:  # warming the cache is optional
        logging.warning(f"live price prefetch skipped: {e}")


def _run_form(form: dict, message: str, history: list, lang: str, data_source: str) -> dict:
    """Farmer mode: validate the form against config.py, answer offline, attach the card."""
    import offline_bot
    from chat_cards import build_card
    from chat_scope import (SUPPORTED_BUY_MANDIS, canonical_crop, canonical_mandi,
                            unsupported_reply)

    form = form if isinstance(form, dict) else {}
    crop = canonical_crop(form.get("crop"))
    origin = canonical_mandi(form.get("origin_mandi"), SUPPORTED_BUY_MANDIS)
    bad = [str(v) for v, ok in ((form.get("crop"), crop), (form.get("origin_mandi"), origin)) if v and not ok]
    if not form.get("crop"):
        bad.append("?")
    if bad or not crop:
        return {"reply": unsupported_reply(bad or ["?"], lang), "tools_used": [], "tool_results": [],
                "provider": "scope", "lang": lang, "data_source": data_source, "card": None}
    try:
        qty = float(form.get("quantity_qtl") or 0)
    except (TypeError, ValueError):
        qty = 0.0
    qty = qty if 0 < qty <= 100000 else None
    clean = {"crop": crop, "origin_mandi": origin, "quantity_qtl": qty}
    o = offline_bot.answer(message, history, lang, override=clean)
    card = build_card(o["tool_results"], message, history, lang, data_source, form=clean)
    return {"reply": o["reply"], "tools_used": o["tools_used"], "tool_results": o["tool_results"],
            "provider": "offline", "lang": lang, "data_source": data_source, "card": card}
