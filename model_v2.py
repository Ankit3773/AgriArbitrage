"""
model_v2.py - Pooled delta model on REAL Agmarknet history (branch model-v2).

Input: data/processed/real_history.csv (built by historical_data.py).

Differences from price_prediction.py (which is imported, never modified):
  * target = price change over the horizon (delta); forecast = current price + predicted delta
  * one pooled model per crop across its mandis, mandi one-hot as a feature
  * cross-mandi features: Delhi price lag_1 / lag_7 (calendar days) for every mandi, plus spread to Delhi
  * scale-free features (log returns vs lags / rolling means) so mandis at different levels can share a model
  * keeps the teammates' calendar + weather features (price_prediction._add_features)
  * models: Naive (delta = 0), Ridge, XGBoost, and the Ridge+XGBoost average
  * TimeSeriesSplit tuning (gap = horizon) and the last `horizon` training days before the cutoff are purged,
    so no training target looks past the cutoff

Scope decisions (Step A review, 2026-11-29):
  * Phagwara dropped (real data only from 2025-11-01)
  * Punjab wheat dropped (only Apr-May procurement trading, ~90% missing); wheat = Delhi + Jaipur
  * NO arrivals feature: resource 35985678 has no arrivals column
  * stale (repeated) prices kept, because the test data has them too

Series preparation matches the teammates' pipeline: data_loader._clean_price_series
(median per day, IQR outliers, daily reindex, forward-fill <= 3 days) and Open-Meteo weather
read from the existing cache files in data/raw/weather/ (read only, no API calls).

Usage:  python3 model_v2.py      (standalone 80/20 evaluation, prints metrics)
"""
import json
import os
import sys
import warnings

import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.model_selection import GridSearchCV, TimeSeriesSplit
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler


def _import_xgboost():
    """
    XGBoost's macOS wheel needs libomp.dylib (normally `brew install libomp`). If it is missing,
    re-run this script once with DYLD_LIBRARY_PATH pointing at the libomp that scikit-learn bundles.
    """
    try:
        from xgboost import XGBRegressor
        return XGBRegressor
    except Exception as e:
        import sklearn
        omp_dir = os.path.join(os.path.dirname(sklearn.__file__), ".dylibs")
        if sys.platform == "darwin" and os.path.isdir(omp_dir) and os.environ.get("_V2_OMP_RETRY") != "1":
            env = dict(os.environ, DYLD_LIBRARY_PATH=omp_dir, _V2_OMP_RETRY="1")
            os.execve(sys.executable, [sys.executable] + sys.argv, env)
        raise RuntimeError("XGBoost cannot load libomp. Run: brew install libomp") from e


XGBRegressor = _import_xgboost()

from config import BUY_MANDIS, PROCESSED_DIR, WEATHER_CACHE_DIR
from data_loader import _clean_price_series
from price_prediction import FEATURES as OLD_FEATURES, HORIZONS, TEST_RATIO, _add_features
from weather import _parse_open_meteo_payload

warnings.filterwarnings("ignore")

REAL_HISTORY = PROCESSED_DIR / "real_history.csv"
EXCLUDE_MANDIS = {"Phagwara"}
PUNJAB_BUY = set(BUY_MANDIS)            # Amritsar, Jalandhar, Ludhiana, Phagwara
EXCLUDE_PAIRS = {("Wheat", m) for m in PUNJAB_BUY}
CROSS_MANDI = "Delhi"
RANDOM_STATE = 42

CAL_WEATHER = ["dow", "month", "sin_y", "cos_y", "festival", "temp", "rain", "humidity_max", "rain7", "temp7"]
RIDGE_GRID = {"ridge__alpha": [0.1, 1.0, 10.0, 100.0, 1000.0]}
XGB_GRID = {
    "max_depth": [2, 3, 4],
    "learning_rate": [0.03, 0.08],
    "n_estimators": [150, 400],
    "min_child_weight": [5, 20],
}


# ── data ──────────────────────────────────────────────────────────────────────
def _weather_from_cache(mandi: str) -> pd.DataFrame:
    """Read cached Open-Meteo archive JSON for one mandi (no network, no writes)."""
    files = sorted(WEATHER_CACHE_DIR.glob(f"{mandi}_archive_*.json"))
    parts = []
    for f in files:
        try:
            parts.append(_parse_open_meteo_payload(json.loads(f.read_text(encoding="utf-8")), mandi))
        except Exception:
            continue
    if not parts:
        return pd.DataFrame(columns=["date", "mandi", "temp", "rain", "humidity_max"])
    w = pd.concat(parts, ignore_index=True).drop_duplicates(subset=["date"], keep="last")
    w["date"] = pd.to_datetime(w["date"])
    return w


def load_series(path=REAL_HISTORY) -> dict:
    """Return {(crop, mandi): daily frame} prepared exactly like the teammates' pipeline."""
    raw = pd.read_csv(path, parse_dates=["date"])
    out = {}
    weather = {}
    for (crop, mandi), g in raw.groupby(["crop", "mandi"]):
        if mandi in EXCLUDE_MANDIS or (crop, mandi) in EXCLUDE_PAIRS:
            continue
        s = _clean_price_series(g[["date", "price", "min_price", "max_price"]].copy())
        if s.empty:
            continue
        if mandi not in weather:
            weather[mandi] = _weather_from_cache(mandi)
        s = s.merge(weather[mandi][["date", "temp", "rain", "humidity_max"]], on="date", how="left")
        s["temp"] = s["temp"].fillna(25.0)
        s["rain"] = s["rain"].fillna(0.0)
        s["humidity_max"] = s["humidity_max"].fillna(60.0)
        s["arrivals"] = 0.0          # not available in the real source
        s["crop"], s["mandi"] = crop, mandi
        out[(crop, mandi)] = s.sort_values("date").reset_index(drop=True)
    return out


def _cross_mandi(series: dict, crop: str) -> pd.Series:
    """Delhi daily price for this crop on a full calendar (ffill <= 3 days)."""
    d = series.get((crop, CROSS_MANDI))
    if d is None:
        return pd.Series(dtype=float)
    s = d.set_index("date")["price"]
    return s.reindex(pd.date_range(s.index.min(), s.index.max(), freq="D")).ffill(limit=3)


def build_crop_frame(series: dict, crop: str, horizon: int) -> pd.DataFrame:
    """Pooled feature frame for one crop and horizon (one row per mandi-observation)."""
    delhi = _cross_mandi(series, crop)
    mandis = sorted(m for (c, m) in series if c == crop)
    parts = []
    for mandi in mandis:
        d = _add_features(series[(crop, mandi)])          # teammates' features, rows = observations
        d["target"] = d["price"].shift(-horizon)          # same target definition as price_prediction.py
        d["delta"] = d["target"] - d["price"]
        lp = np.log(d["price"])
        for lag in (1, 3, 7, 14):
            d[f"ret_{lag}"] = lp - np.log(d[f"lag_{lag}"])
        for w in (7, 14):
            d[f"dev_roll{w}"] = lp - np.log(d[f"roll{w}_mean"])
            d[f"cv_roll{w}"] = d[f"roll{w}_std"] / d[f"roll{w}_mean"]
        # Delhi lags by calendar day; if Delhi has no price that day, fall back to the mandi's own lag
        # so v2 can score every row the teammates' model scores.
        d["delhi_lag_1"] = pd.Series(delhi.reindex(d["date"] - pd.Timedelta(days=1)).values).fillna(d["lag_1"]).values
        d["delhi_lag_7"] = pd.Series(delhi.reindex(d["date"] - pd.Timedelta(days=7)).values).fillna(d["lag_7"]).values
        d["spread_delhi_1"] = lp - np.log(d["delhi_lag_1"])
        d["delhi_ret_7"] = np.log(d["delhi_lag_1"]) - np.log(d["delhi_lag_7"])
        d["unchanged_1"] = (d["price"] == d["lag_1"]).astype(float)   # stale-report flag
        d["mandi"] = mandi
        parts.append(d)
    f = pd.concat(parts, ignore_index=True)
    for m in mandis:
        f[f"is_{m}"] = (f["mandi"] == m).astype(float)
    return f.sort_values(["date", "mandi"]).reset_index(drop=True)


def feature_cols(frame: pd.DataFrame) -> list:
    base = ["price", "lag_1", "lag_3", "lag_7", "lag_14", "roll7_mean", "roll7_std", "roll14_mean",
            "roll14_std", "momentum_7"]
    v2 = ["ret_1", "ret_3", "ret_7", "ret_14", "dev_roll7", "dev_roll14", "cv_roll7", "cv_roll14",
          "delhi_lag_1", "delhi_lag_7", "spread_delhi_1", "delhi_ret_7", "unchanged_1"]
    dummies = [c for c in frame.columns if c.startswith("is_")]
    return [c for c in base + v2 + CAL_WEATHER + dummies if c in frame.columns]


# ── model ─────────────────────────────────────────────────────────────────────
def _fit_models(tr: pd.DataFrame, cols: list, horizon: int):
    X, y = tr[cols].values, tr["delta"].values
    cv = TimeSeriesSplit(n_splits=3, gap=horizon * len(tr["mandi"].unique()))
    ridge = GridSearchCV(make_pipeline(StandardScaler(), Ridge()), RIDGE_GRID, cv=cv,
                         scoring="neg_root_mean_squared_error", n_jobs=-1).fit(X, y)
    xgb = GridSearchCV(
        XGBRegressor(subsample=0.8, colsample_bytree=0.8, tree_method="hist", n_jobs=1,
                     random_state=RANDOM_STATE, verbosity=0),
        XGB_GRID, cv=cv, scoring="neg_root_mean_squared_error", n_jobs=-1).fit(X, y)
    return ridge, xgb


def fit_predict(series: dict, crop: str, horizon: int, cutoff: pd.Timestamp) -> tuple:
    """
    Train on rows with date < cutoff - horizon days (purged), predict every row with date >= cutoff.
    Returns (predictions frame, info dict). Prediction columns are price levels.
    """
    f = build_crop_frame(series, crop, horizon)
    cols = feature_cols(f)
    f = f.dropna(subset=cols + ["target"]).reset_index(drop=True)
    tr = f[f["date"] < cutoff - pd.Timedelta(days=horizon)]
    te = f[f["date"] >= cutoff].copy()
    ridge, xgb = _fit_models(tr, cols, horizon)
    te["pred_Naive"] = te["price"]
    te["pred_Ridge"] = te["price"] + ridge.predict(te[cols].values)
    te["pred_XGBoost"] = te["price"] + xgb.predict(te[cols].values)
    te["pred_Ridge+XGB"] = (te["pred_Ridge"] + te["pred_XGBoost"]) / 2.0
    info = {"crop": crop, "horizon": horizon, "cutoff": cutoff.date(), "n_train": len(tr), "n_test": len(te),
            "ridge_params": ridge.best_params_, "xgb_params": xgb.best_params_}
    keep = ["date", "mandi", "price", "target"] + [c for c in te.columns if c.startswith("pred_")]
    return te[keep], info


def metrics(y, p) -> dict:
    y, p = np.asarray(y, float), np.asarray(p, float)
    return {"RMSE": float(np.sqrt(np.mean((y - p) ** 2))), "MAE": float(np.mean(np.abs(y - p))),
            "MAPE": float(np.mean(np.abs((y - p) / y)) * 100)}


def default_cutoff(series: dict, crop: str) -> pd.Timestamp:
    """Chronological 80/20 on the pooled crop dates."""
    dates = pd.concat([d["date"] for (c, _), d in series.items() if c == crop]).sort_values()
    return pd.Timestamp(dates.iloc[int(len(dates) * (1 - TEST_RATIO))])


if __name__ == "__main__":
    series = load_series()
    crops = sorted({c for c, _ in series})
    rows = []
    for crop in crops:
        cut = default_cutoff(series, crop)
        for h in HORIZONS:
            te, info = fit_predict(series, crop, h, cut)
            print(info)
            for name in ("Naive", "Ridge", "XGBoost", "Ridge+XGB"):
                rows.append({"crop": crop, "horizon": h, "model": name, **metrics(te["target"], te[f"pred_{name}"])})
    r = pd.DataFrame(rows)
    print(r.groupby(["horizon", "model"])[["RMSE", "MAE", "MAPE"]].mean().round(2))
