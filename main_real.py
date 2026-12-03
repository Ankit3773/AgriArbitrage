"""
main_real.py - Run the teammates' 6-module pipeline on REAL Agmarknet history.

Same modules, same order and same results/ files as main.py, but the price table comes from
real_pipeline.build_price_table() (data/processed/real_history.csv) instead of
data_loader.get_price_data(). No teammate file is edited; every module is imported and called.

  [0] real_pipeline      real history -> daily series, exclusions (results/real_data_exclusions.csv)
  [6] weather.py         Open-Meteo merge (run_weather_integration)
  [1] price_prediction   [2] mandi_comparison   [5] profit_calculator
  [3] mandi_recommendation   [4] best_time_to_sell
  -> results/progress_summary.txt with "Data source : real"

Usage:
  python3 historical_data.py      # once, builds data/processed/real_history.csv
  python3 main_real.py            # real-data pipeline (cached weather)
  python3 main_real.py --refresh  # also refresh Open-Meteo weather
  python3 main.py                 # synthetic / data_loader pipeline, unchanged (fallback)
"""
import argparse
import sys
import time
import warnings
from datetime import datetime

import pandas as pd
from dotenv import load_dotenv

from config import BASE_DIR, RESULTS_DIR

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

warnings.filterwarnings("ignore")


def _summary_metrics() -> dict:
    """Same lookups main.py does, plus the per-horizon Naive comparison."""
    out = {k: "N/A" for k in ("best_model", "best_rmse", "best_mae", "best_mape", "best_r2", "naive_rmse",
                              "naive_mae", "naive_mape", "avg_profit", "delhi_profit", "pick_acc")}
    comp_path = RESULTS_DIR / "table_model_comparison.csv"
    if comp_path.exists():
        comp = pd.read_csv(comp_path)
        tuned = comp[comp["stage"] == "tuned"]
        if not tuned.empty:
            top = tuned.sort_values("RMSE").iloc[0]
            out.update(best_model=str(top["model"]), best_rmse=f"{float(top['RMSE']):.3f}",
                       best_mae=f"{float(top['MAE']):.3f}", best_mape=f"{float(top['MAPE']):.2f}",
                       best_r2=f"{float(top['R2']):.3f}")
        base = comp[comp["stage"] == "baseline"]
        if not base.empty:
            out.update(naive_rmse=f"{float(base.iloc[0]['RMSE']):.3f}", naive_mae=f"{float(base.iloc[0]['MAE']):.3f}",
                       naive_mape=f"{float(base.iloc[0]['MAPE']):.2f}")
    bt_path = RESULTS_DIR / "table_arbitrage_backtest.csv"
    if bt_path.exists():
        bt = pd.read_csv(bt_path)
        all_rows = bt[bt["crop"].astype(str).str.strip() == "ALL"]
        if not all_rows.empty:
            r = all_rows.iloc[0]
            out.update(avg_profit=f"{float(r['profit_ai']):.1f}", delhi_profit=f"{float(r['profit_always_delhi']):.1f}",
                       pick_acc=f"{float(r['pick_accuracy_%']):.1f}")
    return out


def main() -> None:
    load_dotenv(BASE_DIR / ".env", override=True)
    parser = argparse.ArgumentParser(description="AgriArbitrage AI – pipeline on real Agmarknet history")
    parser.add_argument("--refresh", action="store_true", help="Refresh Open-Meteo weather (prices come from real_history.csv)")
    parser.add_argument("--skip-weather", action="store_true", help="Skip Open-Meteo (default weather values)")
    args = parser.parse_args()

    t_start = time.time()
    print("=" * 66)
    print("  AgriArbitrage AI – REAL Agmarknet history pipeline")
    print("=" * 66)

    # ── STEP 0: real history -> pipeline schema ──
    print("\n[0] Loading real Agmarknet history (data/processed/real_history.csv)...")
    from real_pipeline import EXCLUSIONS_FILE, build_price_table
    df, cov = build_price_table()
    excl = cov[cov["excluded"]]
    data_source = "real"
    print(f"  Data source: real ({len(df):,} rows, all data_source='real')")
    print(f"  Series kept: {len(cov) - len(excl)} | excluded: {len(excl)} -> {EXCLUSIONS_FILE.name}")
    for _, r in excl.iterrows():
        print(f"    - {r['crop']} @ {r['mandi']}: {r['reason']}")
    d_min, d_max = pd.to_datetime(df["date"]).min().date(), pd.to_datetime(df["date"]).max().date()
    print(f"  Date range: {d_min} -> {d_max}")

    # ── MODULE 6: Weather ──
    if not args.skip_weather:
        from weather import run_weather_integration
        df = run_weather_integration(df, refresh=args.refresh)
    else:
        print("\n[6] Weather Integration... SKIPPED (--skip-weather)")
        for col, val in [("temp", 25.0), ("rain", 0.0), ("humidity_max", 60.0)]:
            if col not in df.columns:
                df[col] = val

    df.to_csv(RESULTS_DIR / "dataset_used.csv", index=False)

    # Crop-specific spoilage (crop_costs.py, sourced) for every net-profit call in modules 5, 3 and 4.
    import crop_costs
    crop_costs.install()
    print(f"  Costs: {crop_costs.SOURCE_NOTE}")

    # ── Modules 1, 2, 5, 3, 4 in main.py order ──
    from price_prediction import run_price_prediction
    predictions_df, test_store = run_price_prediction(df, return_backtest=True)

    from mandi_comparison import run_mandi_comparison
    run_mandi_comparison(df, predictions_df)

    from profit_calculator import run_profit_calculation
    profit_df = run_profit_calculation(predictions_df, df)

    from mandi_recommendation import run_mandi_recommendation
    run_mandi_recommendation(predictions_df, profit_df=profit_df, price_df=df, test_store=test_store)

    from best_time_to_sell import run_best_time_to_sell
    run_best_time_to_sell(predictions_df, price_df=df)

    # ── Progress summary (same format as main.py + date range / exclusions) ──
    m = _summary_metrics()
    elapsed = round(time.time() - t_start, 1)
    excluded_txt = ", ".join(f"{r['crop']}@{r['mandi']}" for _, r in excl.iterrows()) or "none"
    summary_text = "\n".join([
        "PROGRESS SUMMARY – AgriArbitrage AI",
        "=" * 54,
        f"Data source : {data_source}",
        f"Last updated: {datetime.now().strftime('%Y-%m-%d %H:%M')}",
        f"Date range  : {d_min} -> {d_max} (Agmarknet via data.gov.in, resource 35985678-0d79-46b4-9ed6-6f13308a1d24)",
        f"Dataset     : {len(df):,} rows | {df['crop'].nunique()} crops | {df['mandi'].nunique()} mandis | "
        f"{df.groupby(['crop', 'mandi']).ngroups} crop-mandi series",
        f"Crops       : {', '.join(sorted(df['crop'].unique()))}",
        f"Mandis      : {', '.join(sorted(df['mandi'].unique()))}",
        f"Excluded    : {excluded_txt} (not enough real data, see real_data_exclusions.csv)",
        "Arrivals    : not in the real source; set to 0 (neutral feature)",
        "Modules     : Crop Price Prediction, Multi-Mandi Comparison, Best Mandi Recommendation, Best Time to Sell, Net Profit Calculation, Weather Integration",
        f"Best model  : {m['best_model']} (tuned) RMSE={m['best_rmse']}, MAE={m['best_mae']}, MAPE={m['best_mape']}%, R2={m['best_r2']}",
        f"Naive base  : RMSE={m['naive_rmse']}, MAE={m['naive_mae']}, MAPE={m['naive_mape']}%",
        f"Backtest    : AI strategy avg profit Rs {m['avg_profit']}/qtl vs always-Delhi Rs {m['delhi_profit']}/qtl",
        f"Pick accuracy (AI picks same mandi as oracle): {m['pick_acc']}%",
        "Formula     : Profit = (Sell - Buy) - Distance*0.22 - MandiFee(2%) - Loading(15) - Spoilage(crop, ICAR-CIPHET 2015) - Holding",
        f"Total runtime: {elapsed} sec",
    ]) + "\n"
    (RESULTS_DIR / "progress_summary.txt").write_text(summary_text, encoding="utf-8")
    print("\n" + summary_text)
    print("✅ Real-data pipeline complete! Run: python3 dashboard.py")


if __name__ == "__main__":
    main()
