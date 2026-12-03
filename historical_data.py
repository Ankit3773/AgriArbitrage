"""
historical_data.py - Real historical daily Agmarknet prices (2023 onwards).

Source (verified 2026-11-29 against the live API metadata):
  data.gov.in resource 35985678-0d79-46b4-9ed6-6f13308a1d24
  "Variety-wise Daily Market Prices Data of Commodity"
  Ministry of Agriculture and Farmers Welfare / Directorate of Marketing and Inspection (DMI),
  catalog 6141ea17-a69d-4713-b600-0a43c8fd9a6c. Fields: State, District, Market, Commodity,
  Commodity_Code, Variety, Grade, Arrival_Date, Min_Price, Max_Price, Modal_Price.
  NOTE: this resource has NO arrivals (quantity) column.

Fetch strategy: one request per (crop, state, district, calendar year) using
range[Arrival_Date][gte/lte] with limit=5000 in a single page (offset paging on this
resource is not reproducible). Every response must return len(records) == total, or
the window is split in half and retried. Raw responses are cached under
data/raw/history/ so reruns do not hit the API again (use --refresh to refetch).

Cleaning:
  1. exact commodity match, drop Sweet Potato variety, modal price only
  2. drop placeholder rows (modal < Rs 50/qtl) and rows whose modal lies outside
     [0.95*min, 1.05*max]
  3. drop exact duplicates; one value per (date, market) = median over varieties/grades
  4. per-market outliers: |log(price) - rolling median of 15 reports| > max(log 1.6, 5*MAD)
  5. map markets with data_loader._match_canonical_mandi (imported, not modified)
  6. one row per (date, crop, mandi) = median over the matched markets
  No forward fill: missing days stay missing so coverage is honest.

Outputs:
  data/processed/real_history.csv          (date, crop, mandi, price, min_price, max_price, n_markets, markets)
  data/processed/real_history_markets.csv  (per market-day, before step 6, for inspection)
  data/processed/real_history_coverage.csv (coverage report)

Usage:  python3 historical_data.py [--refresh]
"""
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import requests
from dotenv import load_dotenv

from config import ALL_MANDIS, BASE_DIR, CROPS, PROCESSED_DIR, RAW_DIR
from data_loader import HEADERS, _match_canonical_mandi

RESOURCE_ID = "35985678-0d79-46b4-9ed6-6f13308a1d24"
API_URL = f"https://api.data.gov.in/resource/{RESOURCE_ID}"
START_DATE = "2023-01-01"
PAGE_LIMIT = 5000
# HISTORY_OUT_DIR overrides where outputs and the raw cache go (default: data/processed, data/raw/history)
_OUT_DIR = Path(os.getenv("HISTORY_OUT_DIR")) if os.getenv("HISTORY_OUT_DIR") else PROCESSED_DIR
CACHE_DIR = (_OUT_DIR / "raw_cache") if os.getenv("HISTORY_OUT_DIR") else RAW_DIR / "history"
OUT_FILE = _OUT_DIR / "real_history.csv"
MARKETS_FILE = _OUT_DIR / "real_history_markets.csv"
COVERAGE_FILE = _OUT_DIR / "real_history_coverage.csv"

# (state, district) pairs that contain our config.py mandis. district=None means whole state.
# Phagwara APMC sits in Kapurthala district; Delhi is state "NCT of Delhi";
# Chandigarh APMC is under state "Chandigarh"; Jaipur markets are in "Jaipur" and "Jaipur Rural".
QUERY_AREAS = [
    ("Punjab", "Amritsar"),
    ("Punjab", "Jalandhar"),
    ("Punjab", "Ludhiana"),
    ("Punjab", "Kapurthala"),
    ("Chandigarh", None),
    ("NCT of Delhi", None),
    ("Rajasthan", "Jaipur"),
    ("Rajasthan", "Jaipur Rural"),
]

MIN_VALID_PRICE = 50.0


def _api_key() -> str:
    load_dotenv(BASE_DIR / ".env", override=True)
    return os.getenv("DATA_GOV_API_KEY", "").strip()


def _get(params: dict, tries: int = 4) -> dict:
    last = None
    for i in range(tries):
        try:
            r = requests.get(API_URL, params=params, headers=HEADERS, timeout=(10, 120))
            if r.status_code == 200:
                return r.json()
            last = f"HTTP {r.status_code}"
        except Exception as e:  # timeouts / SSL errors are common on this gateway
            last = str(e)
        time.sleep(2 * (i + 1))
    raise RuntimeError(f"API failed after {tries} tries: {last}")


def _fetch_window(key, crop, state, district, gte, lte, refresh=False) -> list:
    """Fetch one date window; split it if the API reports more rows than one page."""
    tag = f"{crop}_{state}_{district or 'ALL'}_{gte}_{lte}".replace(" ", "_")
    cache = CACHE_DIR / f"{tag}.json"
    if cache.exists() and not refresh:
        return json.loads(cache.read_text(encoding="utf-8"))

    params = {
        "api-key": key, "format": "json", "limit": PAGE_LIMIT,
        "filters[State]": state, "filters[Commodity]": crop,
        "range[Arrival_Date][gte]": gte, "range[Arrival_Date][lte]": lte,
    }
    if district:
        params["filters[District]"] = district
    j = _get(params)
    total = int(j.get("total") or 0)
    recs = j.get("records", []) or []
    if total > PAGE_LIMIT or len(recs) != total:
        # split the window in half and fetch each part
        a, b = pd.Timestamp(gte), pd.Timestamp(lte)
        if a >= b:
            raise RuntimeError(f"{tag}: cannot split, total={total}, got={len(recs)}")
        mid = a + (b - a) / 2
        left = _fetch_window(key, crop, state, district, gte, mid.strftime("%Y-%m-%d"), refresh)
        right = _fetch_window(key, crop, state, district,
                              (mid + pd.Timedelta(days=1)).strftime("%Y-%m-%d"), lte, refresh)
        recs = left + right
    cache.write_text(json.dumps(recs), encoding="utf-8")
    return recs


def fetch_raw(refresh: bool = False) -> pd.DataFrame:
    key = _api_key()
    if not key:
        raise SystemExit("DATA_GOV_API_KEY missing in .env")
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    end_year = date.today().year
    jobs = []
    for crop in CROPS:
        for state, district in QUERY_AREAS:
            for y in range(int(START_DATE[:4]), end_year + 1):
                jobs.append((crop, state, district, f"{y}-01-01", f"{y}-12-31"))

    rows, failed = [], []
    with ThreadPoolExecutor(max_workers=4) as ex:
        futs = {ex.submit(_fetch_window, key, *j, refresh): j for j in jobs}
        for f in as_completed(futs):
            j = futs[f]
            try:
                rows.extend(f.result())
            except Exception as e:
                failed.append((j, str(e)))
    if failed:
        for j, e in failed:
            print("  FAILED", j, e)
        raise SystemExit(f"{len(failed)} windows failed; rerun (cached windows are kept)")
    return pd.DataFrame(rows)


def _num(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s.astype(str).str.replace(",", ""), errors="coerce")


def clean(raw: pd.DataFrame):
    stats = {"raw_rows": len(raw)}
    d = raw.rename(columns=str.lower).copy()
    d["date"] = pd.to_datetime(d["arrival_date"], format="%d/%m/%Y", errors="coerce")
    for c in ("min_price", "max_price", "modal_price"):
        d[c] = _num(d[c])
    d = d[d["date"] >= START_DATE]
    d = d[d["commodity"].isin(CROPS.keys())]
    d = d[~d["variety"].astype(str).str.contains("sweet", case=False)]
    stats["after_scope"] = len(d)

    d = d.dropna(subset=["date", "modal_price"])
    d = d[d["modal_price"] >= MIN_VALID_PRICE]
    stats["after_placeholder"] = len(d)
    lo = d["min_price"].where(d["min_price"] > 0)
    hi = d["max_price"].where(d["max_price"] > 0)
    bad = ((lo.notna()) & (d["modal_price"] < 0.95 * lo)) | ((hi.notna()) & (d["modal_price"] > 1.05 * hi))
    d = d[~bad]
    stats["after_minmax_check"] = len(d)
    d = d.drop_duplicates(subset=["date", "state", "district", "market", "commodity", "variety", "grade", "modal_price"])
    stats["after_dedup"] = len(d)

    # one value per (date, market)
    m = (d.groupby(["commodity", "state", "district", "market", "date"], as_index=False)
           .agg(price=("modal_price", "median"), min_price=("min_price", "min"), max_price=("max_price", "max")))
    stats["market_days"] = len(m)

    # per-market rolling-median outlier filter
    keep = []
    for _, g in m.groupby(["commodity", "state", "district", "market"]):
        g = g.sort_values("date")
        if len(g) >= 10:
            lp = np.log(g["price"])
            med = lp.rolling(15, center=True, min_periods=5).median()
            dev = (lp - med).abs()
            mad = 1.4826 * dev.median()
            thr = max(np.log(1.6), 5 * mad)
            g = g[~(dev > thr)]
        keep.append(g)
    m = pd.concat(keep, ignore_index=True)
    stats["after_outliers"] = len(m)

    # map to config.py mandis via the teammates' matcher (imported, unchanged)
    m["mandi"] = [
        _match_canonical_mandi(str(mk), str(ds), str(st))
        for mk, ds, st in zip(m["market"], m["district"], m["state"])
    ]
    m = m[m["mandi"].notna()].rename(columns={"commodity": "crop"})
    stats["mapped_market_days"] = len(m)

    out = (m.groupby(["date", "crop", "mandi"], as_index=False)
             .agg(price=("price", "median"), min_price=("min_price", "min"),
                  max_price=("max_price", "max"), n_markets=("market", "nunique"),
                  markets=("market", lambda s: "|".join(sorted(set(s))))))
    out["state"] = out["mandi"].map(lambda x: ALL_MANDIS[x]["state"])
    out["data_source"] = "real"
    out = out.sort_values(["crop", "mandi", "date"]).reset_index(drop=True)
    stats["final_rows"] = len(out)
    return out, m, stats


def coverage(df: pd.DataFrame, end: pd.Timestamp) -> pd.DataFrame:
    start = pd.Timestamp(START_DATE)
    rows = []
    for crop in CROPS:
        for mandi in ALL_MANDIS:
            g = df[(df["crop"] == crop) & (df["mandi"] == mandi)].sort_values("date")
            if g.empty:
                rows.append({"crop": crop, "mandi": mandi, "first": None, "last": None, "days": 0,
                             "span_days": 0, "pct_missing_span": 100.0,
                             "pct_missing_since_2023": 100.0, "longest_gap_days": None, "n_markets": 0})
                continue
            span = (g["date"].max() - g["date"].min()).days + 1
            full = (end - start).days + 1
            gaps = g["date"].diff().dt.days.fillna(1) - 1
            rows.append({
                "crop": crop, "mandi": mandi,
                "first": g["date"].min().date(), "last": g["date"].max().date(),
                "days": len(g), "span_days": span,
                "pct_missing_span": round(100 * (1 - len(g) / span), 1),
                "pct_missing_since_2023": round(100 * (1 - len(g) / full), 1),
                "longest_gap_days": int(gaps.max()),
                "n_markets": int(len(set("|".join(g["markets"]).split("|")))),
            })
    return pd.DataFrame(rows)


def build(refresh: bool = False) -> pd.DataFrame:
    print("Fetching real history from data.gov.in resource", RESOURCE_ID)
    raw = fetch_raw(refresh=refresh)
    print(f"  raw rows: {len(raw):,}")
    out, markets, stats = clean(raw)
    _OUT_DIR.mkdir(parents=True, exist_ok=True)
    out.to_csv(OUT_FILE, index=False, date_format="%Y-%m-%d")
    markets.to_csv(MARKETS_FILE, index=False, date_format="%Y-%m-%d")
    cov = coverage(out, raw_end := pd.to_datetime(raw["Arrival_Date"], format="%d/%m/%Y", errors="coerce").max())
    cov.to_csv(COVERAGE_FILE, index=False)
    print("Cleaning:", stats)
    print(f"Latest date in source: {raw_end.date()}")
    print(f"Saved {OUT_FILE} ({len(out):,} rows)")
    with pd.option_context("display.width", 200, "display.max_rows", 100):
        print(cov.to_string(index=False))
    return out


if __name__ == "__main__":
    build(refresh="--refresh" in sys.argv)
