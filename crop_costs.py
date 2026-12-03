"""
crop_costs.py - Crop-specific spoilage (transit + market handling loss) for net-profit maths.

Why: profit_calculator.py (teammate file, not edited) charges a flat, unsourced shrinkage % per crop
(config.CROPS[...]["shrinkage_pct"]) even when the produce never leaves the origin mandi, and the same
freight rate (config.FREIGHT_PER_QTL_KM = Rs 0.22/qtl/km) for every crop.

What this module changes:
  * Spoilage = sell price x (transport-stage loss % + wholesaler-stage loss %) per crop, from the
    ICAR-CIPHET national post-harvest loss study (2012-14 survey, report 2015). Charged only when the
    produce is moved to another mandi (distance_km > 0); selling at the origin has no transit loss.
  * Freight stays config.FREIGHT_PER_QTL_KM for all crops: no reputable source we found gives a
    crop-specific Rs/qtl/km truck rate for these four crops, so we do not invent one.
  * Holding (store_per_day), mandi fee and loading are unchanged (profit_calculator's values).

Sources (losses, % of quantity):
  [1] ICAR-CIPHET, "Assessment of Quantitative Harvest and Post-Harvest Losses of Major Crops/
      Commodities in India" (Jha et al., 2015), stage-wise tables as presented by Dr S.N. Jha (ICAR),
      MACS-G20 workshop 2023: https://www.macs-g20.org/fileadmin/macs/Activities/2023_FLW_WS/Dr._S._N._Jha.pdf
  [2] PIB, 20 Dec 2022, Lok Sabha reply "Post Harvest Food Loss" (CIPHET 2015 vegetables 4.58-12.44%,
      cereals 4.65-5.99%; NABCONS 2022 vegetables 4.87-11.61%, cereals 3.89-5.92%):
      https://www.pib.gov.in/Pressreleaseshare.aspx?PRID=1885038
  [3] PIB, 01 Aug 2025, "NABCONS Study Assesses Post-Harvest Losses Across 54 Crops During 2020-22",
      Annexure-II Table-2 (farm-level / market-level loss %):
      https://www.pib.gov.in/PressReleasePage.aspx?PRID=2151371
"""
from __future__ import annotations

try:
    from config import FREIGHT_PER_QTL_KM
except ImportError:  # pragma: no cover
    FREIGHT_PER_QTL_KM = 0.22

# transit = "Transport" stage loss, market = "Wholesaler" stage loss (ICAR-CIPHET 2015, source [1]).
# nabcons_market = NABCONS 2022 market-level loss (source [3]), kept for cross-checking only.
CROP_COSTS = {
    "Tomato": {"transit_loss_pct": 1.75, "market_loss_pct": 1.26, "ciphet_total_pct": 12.44, "nabcons_market_pct": 3.25},
    "Onion":  {"transit_loss_pct": 0.51, "market_loss_pct": 0.77, "ciphet_total_pct": 8.20,  "nabcons_market_pct": 1.96},
    "Potato": {"transit_loss_pct": 0.72, "market_loss_pct": 0.34, "ciphet_total_pct": 7.32,  "nabcons_market_pct": 0.86},
    "Wheat":  {"transit_loss_pct": 0.08, "market_loss_pct": 0.10, "ciphet_total_pct": 4.93,  "nabcons_market_pct": 0.56},
}
SOURCE_NOTE = ("Spoilage: ICAR-CIPHET post-harvest loss study (2015), transport + wholesaler stage; "
               "freight: Rs %.2f/qtl/km for all crops (config.py)" % FREIGHT_PER_QTL_KM)


def spoilage_pct(crop: str, distance_km: float | None = None) -> float | None:
    """Fraction of the sell price lost to spoilage when the crop is moved, or None for an unknown crop."""
    c = CROP_COSTS.get((crop or "").strip().title())
    if c is None:
        return None
    if distance_km is not None and float(distance_km) <= 0:
        return 0.0
    return round((c["transit_loss_pct"] + c["market_loss_pct"]) / 100.0, 6)


def spoilage_cost(crop: str, sell_price: float, distance_km: float | None = None) -> float:
    """Rs/qtl spoilage for this trip (0 for unknown crops or no trip)."""
    pct = spoilage_pct(crop, distance_km)
    return round(float(sell_price) * pct, 2) if pct else 0.0


def _base():
    import profit_calculator
    return getattr(profit_calculator, "_original_calculate_net_profit", profit_calculator.calculate_net_profit)


def calculate_net_profit(crop, buy_mandi, sell_mandi, buy_price, sell_price, distance_km=None, days_held=0) -> dict:
    """
    Same signature and keys as profit_calculator.calculate_net_profit, with shrinkage_loss replaced by
    the sourced crop spoilage for this trip. Crops not in CROP_COSTS keep profit_calculator's value.
    Adds spoilage_pct and cost_source.
    """
    res = dict(_base()(crop, buy_mandi, sell_mandi, buy_price, sell_price, distance_km=distance_km, days_held=days_held))
    pct = spoilage_pct(crop, res["distance_km"])
    if pct is None:
        return res
    new_loss = round(float(sell_price) * pct, 2)
    delta = new_loss - res["shrinkage_loss"]
    res["shrinkage_loss"] = new_loss
    res["total_cost"] = round(res["total_cost"] + delta, 2)
    res["net_profit_per_qtl"] = round(res["net_profit_per_qtl"] - delta, 2)
    res["spoilage_pct"] = round(pct * 100, 2)
    res["cost_source"] = SOURCE_NOTE
    return res


def install() -> None:
    """
    Make the teammates' pipeline use these costs without editing their files: replace
    profit_calculator.calculate_net_profit (looked up at call time by run_profit_calculation) and the
    name already bound in mandi_recommendation / best_time_to_sell if they were imported.
    Call before running the modules (main_real.py does).
    """
    import sys
    import profit_calculator
    if not hasattr(profit_calculator, "_original_calculate_net_profit"):
        profit_calculator._original_calculate_net_profit = profit_calculator.calculate_net_profit
    profit_calculator.calculate_net_profit = calculate_net_profit
    for name in ("mandi_recommendation", "best_time_to_sell"):
        mod = sys.modules.get(name)
        if mod is not None and hasattr(mod, "calculate_net_profit"):
            mod.calculate_net_profit = calculate_net_profit


def cost_table() -> list[dict]:
    """Per-crop values used, for the dashboard / chat / docs."""
    return [{"crop": k, "freight_rs_per_qtl_km": FREIGHT_PER_QTL_KM,
             "transit_loss_pct": v["transit_loss_pct"], "market_loss_pct": v["market_loss_pct"],
             "spoilage_pct_per_trip": round(v["transit_loss_pct"] + v["market_loss_pct"], 2)}
            for k, v in CROP_COSTS.items()]


if __name__ == "__main__":
    print(SOURCE_NOTE)
    for r in cost_table():
        print(r)
