"""
real_pipeline.py - Turn real Agmarknet history into the price table the teammates' pipeline expects.

Input : data/processed/real_history.csv   (built by historical_data.py, data.gov.in resource 35985678)
Output: a DataFrame with the same columns data_loader.get_price_data() returns
        (date, crop, mandi, state, price, min_price, max_price, arrivals, rain, temp, data_source)
        plus results/real_data_exclusions.csv.

Nothing here edits a teammate file; main_real.py imports and runs their modules on this table.

Rules
-----
* data_source = "real" on every row. Excluded series are dropped, NEVER filled with synthetic data.
* Daily series: each crop x mandi is reindexed to a continuous calendar and gaps of at most 3 days
  are forward-filled (same limit as data_loader._clean_price_series). Days inside longer gaps
  stay missing and are dropped, because the downstream modules read prices with .iloc / .loc and
  cannot take NaN prices. price_prediction.py builds lags with shift(), so across such a gap a
  "lag" spans more than one calendar day; real_data_exclusions.csv reports how many days that affects.
* Arrivals: the real source has no arrivals column. arrivals is set to 0.0 on every row, which is
  exactly what data_loader.fetch_real_data produces when the API has no arrivals field, so the
  feature is constant and carries no signal (neutral) in price_prediction.py.
* rain/temp start at the data_loader defaults (0.0 / 25.0) and are replaced by Open-Meteo values
  in weather.run_weather_integration, exactly as in main.py.
* Exclusion rule: drop a crop x mandi series if it has fewer than 365 days with a real price, or if
  more than 40% of the days from 2024-01-01 to the last date in the dataset have no real price.
"""
import pandas as pd

from config import ALL_MANDIS, CROPS, PROCESSED_DIR, RESULTS_DIR

REAL_HISTORY = PROCESSED_DIR / "real_history.csv"
EXCLUSIONS_FILE = RESULTS_DIR / "real_data_exclusions.csv"
MIN_DAYS = 365
MAX_MISSING_PCT = 40.0
MISSING_FROM = pd.Timestamp("2024-01-01")
FFILL_LIMIT = 3
COLUMNS = ["date", "crop", "mandi", "state", "price", "min_price", "max_price",
           "arrivals", "rain", "temp", "data_source"]


def load_real_history(path=REAL_HISTORY) -> pd.DataFrame:
    if not path.exists():
        raise SystemExit(f"{path} not found. Run: python3 historical_data.py")
    df = pd.read_csv(path, parse_dates=["date"])
    return df[df["crop"].isin(CROPS) & df["mandi"].isin(ALL_MANDIS)]


def coverage_table(raw: pd.DataFrame) -> pd.DataFrame:
    """One row per config.py crop x mandi with the numbers the exclusion rule uses."""
    end = raw["date"].max()
    window_days = (end - MISSING_FROM).days + 1
    rows = []
    for crop in CROPS:
        for mandi in ALL_MANDIS:
            g = raw[(raw["crop"] == crop) & (raw["mandi"] == mandi)]
            days = int(g["date"].nunique())
            in_window = int(g.loc[g["date"] >= MISSING_FROM, "date"].nunique())
            missing = round(100.0 * (1 - in_window / window_days), 1)
            reasons = []
            if days < MIN_DAYS:
                reasons.append(f"only {days} days of real prices (< {MIN_DAYS})")
            if missing > MAX_MISSING_PCT:
                reasons.append(f"{missing}% of days missing since {MISSING_FROM.date()} (> {MAX_MISSING_PCT:g}%)")
            rows.append({
                "crop": crop, "mandi": mandi,
                "first_date": g["date"].min().date() if days else None,
                "last_date": g["date"].max().date() if days else None,
                "days_with_price": days,
                "pct_missing_since_2024": missing,
                "excluded": bool(reasons),
                "reason": "; ".join(reasons),
            })
    return pd.DataFrame(rows)


def _daily(g: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """Continuous calendar, forward-fill <= 3 days; returns (frame, days left missing)."""
    g = g.sort_values("date").set_index("date")
    idx = pd.date_range(g.index.min(), g.index.max(), freq="D")
    g = g.reindex(idx)
    for c in ("price", "min_price", "max_price"):
        g[c] = g[c].ffill(limit=FFILL_LIMIT)
    unfilled = int(g["price"].isna().sum())
    g = g.dropna(subset=["price"])
    g.index.name = "date"
    return g.reset_index(), unfilled


def build_price_table(write_exclusions: bool = True) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (price table in get_price_data() schema, exclusions/coverage table)."""
    raw = load_real_history()
    cov = coverage_table(raw)
    keep = set(zip(cov.loc[~cov["excluded"], "crop"], cov.loc[~cov["excluded"], "mandi"]))

    parts, filled, unfilled = [], {}, {}
    for (crop, mandi), g in raw.groupby(["crop", "mandi"]):
        if (crop, mandi) not in keep:
            continue
        d, n_unfilled = _daily(g[["date", "price", "min_price", "max_price"]])
        filled[(crop, mandi)] = len(d) - g["date"].nunique()
        unfilled[(crop, mandi)] = n_unfilled
        d["crop"], d["mandi"] = crop, mandi
        d["state"] = ALL_MANDIS[mandi]["state"]
        d["min_price"] = d["min_price"].fillna(d["price"])
        d["max_price"] = d["max_price"].fillna(d["price"])
        d["arrivals"] = 0.0      # not in the real source: constant -> neutral feature
        d["rain"] = 0.0          # replaced by Open-Meteo in weather.run_weather_integration
        d["temp"] = 25.0
        d["data_source"] = "real"
        parts.append(d[COLUMNS])

    cov["ffilled_days"] = [filled.get((c, m), 0) for c, m in zip(cov["crop"], cov["mandi"])]
    cov["days_left_missing_gt3"] = [unfilled.get((c, m), 0) for c, m in zip(cov["crop"], cov["mandi"])]
    if write_exclusions:
        RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        cov.to_csv(EXCLUSIONS_FILE, index=False)

    df = pd.concat(parts, ignore_index=True).sort_values(["crop", "mandi", "date"]).reset_index(drop=True)
    return df, cov


if __name__ == "__main__":
    df, cov = build_price_table(write_exclusions=False)
    with pd.option_context("display.width", 200):
        print(cov.to_string(index=False))
    print(f"\n{len(df):,} rows, {df.groupby(['crop', 'mandi']).ngroups} series, "
          f"{df['date'].min().date()} -> {df['date'].max().date()}")
