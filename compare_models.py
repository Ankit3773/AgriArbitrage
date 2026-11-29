"""
compare_models.py - Teammates' current approach vs model_v2 on the SAME real test points.

Current approach: price_prediction._train_one_horizon (called as is, never modified), one series per
crop x mandi, chronological 80/20 split by rows, Naive + tuned Ridge / RandomForest / GradientBoosting.
Its metric rows are scored on its own test rows; its test bundle gives the dates of those rows.

model_v2: one pooled model per crop. For each crop and horizon the training cutoff is the EARLIEST test
start date among that crop's series, so v2 never trains on any row the current approach tests on
(v2 therefore sees slightly less training data). v2 is then scored on exactly the same
(mandi, date, target) rows. Both sides use the same prepared real series (model_v2.load_series).

Metrics: RMSE / MAE / MAPE per series, then averaged across series (same convention as
results/table_model_comparison.csv). Skill % = 100 * (1 - RMSE_model / RMSE_Naive).

Note: the current approach's "best model" is picked by TEST RMSE inside _train_one_horizon, which is
optimistic. It is reported as "Current best-of-3 (picked on test)"; the individual tuned models are
reported too.

Outputs: results/v2_comparison.csv, results/graph_v2_comparison.png
Usage:   python3 compare_models.py
"""
import warnings

import model_v2  # noqa: F401  (must come first: sets up XGBoost's libomp on macOS)
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from config import RESULTS_DIR
from model_v2 import fit_predict, load_series, metrics
from price_prediction import HORIZONS, _train_one_horizon

warnings.filterwarnings("ignore")

OUT_CSV = RESULTS_DIR / "v2_comparison.csv"
OUT_PNG = RESULTS_DIR / "graph_v2_comparison.png"
V2_MODELS = ["Naive", "Ridge", "XGBoost", "Ridge+XGB"]


def main():
    series = load_series()
    crops = sorted({c for c, _ in series})
    per_series = []     # one row per crop x mandi x horizon x model
    points = []         # per test point: actual, naive, current best, v2 preds

    for crop in crops:
        mandis = sorted(m for c, m in series if c == crop)
        for h in HORIZONS:
            bundles = {}
            for mandi in mandis:
                rows, _, bundle, _ = _train_one_horizon(series[(crop, mandi)], crop, mandi, h)
                if not rows or bundle is None:
                    continue
                bundles[mandi] = bundle
                for r in rows:
                    if r["stage"] in ("baseline", "tuned"):
                        per_series.append({"crop": crop, "mandi": mandi, "horizon": h,
                                           "model": f"Current {r['model']}", "RMSE": r["RMSE"],
                                           "MAE": r["MAE"], "MAPE": r["MAPE"]})
            if not bundles:
                continue
            cutoff = min(pd.Timestamp(b["dates"].min()) for b in bundles.values())
            v2, info = fit_predict(series, crop, h, cutoff)
            print(f"  {crop:6s} h={h}: cutoff {info['cutoff']}, v2 train {info['n_train']}, "
                  f"xgb {info['xgb_params']}, ridge {info['ridge_params']}")

            for mandi, b in bundles.items():
                cur = pd.DataFrame({"date": pd.to_datetime(b["dates"]), "actual": b["actual"],
                                    "pred_Current best": b["pred"]})
                cur["mandi"] = mandi
                m = cur.merge(v2[v2["mandi"] == mandi], on=["date", "mandi"], how="left")
                if m["target"].isna().any():
                    raise RuntimeError(f"v2 missing {m['target'].isna().sum()} test rows for {crop}/{mandi}/h{h}")
                if not np.allclose(m["target"], m["actual"]):
                    raise RuntimeError(f"target mismatch for {crop}/{mandi}/h{h}")
                per_series.append({"crop": crop, "mandi": mandi, "horizon": h,
                                   "model": f"Current best-of-3 (picked on test: {b['model']})",
                                   **metrics(m["actual"], m["pred_Current best"])})
                for name in V2_MODELS[1:]:
                    per_series.append({"crop": crop, "mandi": mandi, "horizon": h, "model": f"v2 {name}",
                                       **metrics(m["actual"], m[f"pred_{name}"])})
                m["crop"], m["horizon"] = crop, h
                points.append(m)

    ps = pd.DataFrame(per_series)
    ps.loc[ps["model"].str.startswith("Current best-of-3"), "model"] = "Current best-of-3 (picked on test)"
    ps["model"] = ps["model"].replace({"Current Naive": "Naive"})
    pts = pd.concat(points, ignore_index=True)

    # ── summary: mean of per-series metrics, by horizon ──
    summ = ps.groupby(["horizon", "model"], as_index=False)[["RMSE", "MAE", "MAPE"]].mean()
    naive = summ[summ["model"] == "Naive"].set_index("horizon")
    for col in ("RMSE", "MAE"):
        summ[f"skill_{col}_vs_naive_pct"] = summ.apply(
            lambda r: 100 * (1 - r[col] / naive.loc[r["horizon"], col]), axis=1)
    summ["scope"] = "all"

    # ── per crop ──
    pc = ps.groupby(["crop", "horizon", "model"], as_index=False)[["RMSE", "MAE", "MAPE"]].mean()
    nc = pc[pc["model"] == "Naive"].set_index(["crop", "horizon"])
    pc["skill_RMSE_vs_naive_pct"] = pc.apply(
        lambda r: 100 * (1 - r["RMSE"] / nc.loc[(r["crop"], r["horizon"]), "RMSE"]), axis=1)
    pc["skill_MAE_vs_naive_pct"] = pc.apply(
        lambda r: 100 * (1 - r["MAE"] / nc.loc[(r["crop"], r["horizon"]), "MAE"]), axis=1)
    pc["scope"] = pc["crop"]

    # ── stale-price effect: test points where the price did / did not move ──
    stale_rows = []
    for h, g in pts.groupby("horizon"):
        moved = g["actual"] != g["price"]
        for label, sub in (("price unchanged", g[~moved]), ("price moved", g[moved])):
            nv = metrics(sub["actual"], sub["price"])
            for name, col in [("Naive", "price"), ("Current best-of-3 (picked on test)", "pred_Current best"),
                              ("v2 Ridge", "pred_Ridge"), ("v2 XGBoost", "pred_XGBoost"),
                              ("v2 Ridge+XGB", "pred_Ridge+XGB")]:
                mm = metrics(sub["actual"], sub[col])
                stale_rows.append({"scope": f"pooled points, {label} ({100 * len(sub) / len(g):.0f}% of test)",
                                   "horizon": h, "model": name, **mm,
                                   "skill_RMSE_vs_naive_pct": 100 * (1 - mm["RMSE"] / nv["RMSE"]) if nv["RMSE"] else np.nan,
                                   "skill_MAE_vs_naive_pct": 100 * (1 - mm["MAE"] / nv["MAE"]) if nv["MAE"] else np.nan})
    st = pd.DataFrame(stale_rows)

    out = pd.concat([summ, pc, st], ignore_index=True)
    out = out[["scope", "crop", "horizon", "model", "RMSE", "MAE", "MAPE",
               "skill_RMSE_vs_naive_pct", "skill_MAE_vs_naive_pct"]].round(2)
    out.to_csv(OUT_CSV, index=False)
    print(f"\nSaved {OUT_CSV}")
    with pd.option_context("display.width", 220, "display.max_rows", 400):
        print(out[out["scope"] == "all"].to_string(index=False))
        print(out[out["scope"].str.startswith("pooled")].to_string(index=False))

    # ── chart: skill vs Naive (RMSE and MAE) per horizon ──
    order = ["Current Ridge", "Current RandomForest", "Current GradientBoosting",
             "Current best-of-3 (picked on test)", "v2 Ridge", "v2 XGBoost", "v2 Ridge+XGB"]
    colors = ["#b0bec5", "#90a4ae", "#78909c", "#546e7a", "#a5d6a7", "#66bb6a", "#2e7d32"]
    fig, axes = plt.subplots(1, 2, figsize=(14, 5), sharey=False)
    for ax, col in zip(axes, ["skill_RMSE_vs_naive_pct", "skill_MAE_vs_naive_pct"]):
        piv = summ.pivot(index="horizon", columns="model", values=col).reindex(columns=order)
        piv.plot(kind="bar", ax=ax, color=colors, edgecolor="white", width=0.85, legend=False)
        ax.axhline(0, color="black", lw=0.8)
        ax.set_title(f"{col.split('_')[1]} skill vs Naive (%)  ↑ better", fontsize=12, fontweight="bold")
        ax.set_xlabel("Horizon (days)")
        ax.set_ylabel("% better than Naive (negative = worse)")
        ax.tick_params(axis="x", rotation=0)
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(handles, labels, loc="lower center", ncol=4, fontsize=9, frameon=False)
    fig.suptitle("Real Agmarknet data (2023-2026): current per-series models vs pooled model_v2, same test rows",
                 fontsize=12)
    plt.tight_layout(rect=(0, 0.1, 1, 0.95))
    plt.savefig(OUT_PNG, dpi=130, bbox_inches="tight")
    plt.close()
    print(f"Saved {OUT_PNG}")


if __name__ == "__main__":
    main()
