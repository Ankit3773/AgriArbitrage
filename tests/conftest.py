"""
Shared fixtures for the chat-layer tests.

Tests never touch the network or the real results/ folder:
  * results CSVs come from tests/fixtures/results (a small synthetic copy)
  * DEMO_MODE=1 (offline rule-based bot) unless a test sets up providers itself
  * the live Agmarknet lookup is stubbed to "no live price today"
  * the per-market history (nearest_mandi.py) comes from tests/fixtures/history, "today" = 2026-12-02
  * the live district rows (mandi overview) are stubbed: Amritsar has today's rows (LIVE_DISTRICT_ROWS),
    other districts report nothing today, data/processed/real_history.csv is not read
  * the per-IP rate limiter is reset before every test
  * selling advice (sell_advisor.py): the price rows come from SALE_ROWS (empty by default, so the older
    pipeline / nearby answers are what most tests see; tests/test_sell_advisor.py fills it), and the
    Open-Meteo rain lookup returns "no forecast" unless a test sets RAIN
"""
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "results"
HISTORY = Path(__file__).resolve().parent / "fixtures" / "history" / "real_history_markets.csv"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import chat_engine  # noqa: E402  (loads .env once; tests override the env below)
import chat_scope  # noqa: E402


def point_results_to(monkeypatch, folder: Path):
    monkeypatch.setattr(chat_engine, "RESULTS_DIR", folder)
    monkeypatch.setattr(chat_scope, "SUMMARY_PATH", folder / "progress_summary.txt")
    monkeypatch.setattr(chat_scope, "EXCLUSIONS_PATH", folder / "real_data_exclusions.csv")


def _row(commodity, market, modal, lo=None, hi=None, district="Amritsar"):
    return {"commodity": commodity, "market": market, "district": district, "state": "Punjab", "variety": "Other",
            "min_price_rs_qtl": lo or modal, "max_price_rs_qtl": hi or modal, "modal_price_rs_qtl": modal,
            "arrival_date": "02/12/2026"}


# Today's Agmarknet rows for Amritsar district (shape of live_prices.get_live_district_rows).
LIVE_DISTRICT_ROWS = {
    ("Punjab", "Amritsar"): [
        _row("Potato", "Rayya APMC", 700.0, 600.0, 800.0),
        _row("Onion", "Rayya APMC", 4020.0, 3800.0, 4200.0),
        _row("Tomato", "Rayya APMC", 655.0),
        _row("Cauliflower", "Majitha APMC", 700.0),
        _row("Cauliflower", "Rayya APMC", 2950.0),
        _row("Carrot", "Chogawan APMC", 1400.0),
        _row("Spinach", "Majitha APMC", 700.0),
    ],
}


# (crop, origin) -> price rows for sell_advisor (shape of sell_advisor._price_rows); mandi -> rain outlook
SALE_ROWS: dict = {}
RAIN: dict = {}


def stub_district_rows(state, districts, max_age_days=2):
    rows = [r for d in districts for r in LIVE_DISTRICT_ROWS.get((state, d), [])]
    return {"rows": rows, "api_ok": True, "failed": [], "arrival_date": "02/12/2026" if rows else None}


@pytest.fixture(autouse=True)
def offline_env(monkeypatch):
    monkeypatch.setenv("DEMO_MODE", "1")
    point_results_to(monkeypatch, FIXTURES)
    chat_engine._rate.clear()
    # Road km: the static config.py table, not the machine's OSRM cache in data/raw (tests must not
    # depend on local data; the app uses the cache when it exists, same function either way).
    import config
    monkeypatch.setattr(config, "DISTANCES_CACHE_FILE", FIXTURES / "no_distance_cache.json")

    def no_live(crop, mandi=None):
        return {"crop": crop, "mandi": mandi, "available": False, "api_ok": True, "prices": [],
                "source": "Agmarknet (data.gov.in)", "message": "stub: no live price in tests"}
    import live_prices
    monkeypatch.setattr(live_prices, "get_live_mandi_prices", no_live)
    import nearest_mandi
    from datetime import date
    monkeypatch.setattr(nearest_mandi, "MARKETS_PATH", HISTORY)
    monkeypatch.setattr(nearest_mandi, "_today", lambda: date(2026, 12, 2))
    monkeypatch.setattr(live_prices, "get_live_region_rows",
                        lambda crop, states: {"rows": [], "failed_states": [], "api_ok": True})
    monkeypatch.setattr(live_prices, "get_live_district_rows", stub_district_rows)
    import mandi_overview
    monkeypatch.setattr(mandi_overview, "REAL_HISTORY_PATH", HISTORY.parent / "no_real_history.csv")
    import sell_advisor
    import weather_alert
    SALE_ROWS.clear()
    RAIN.clear()
    monkeypatch.setattr(sell_advisor, "_price_rows", lambda crop, origin: [dict(r) for r in SALE_ROWS.get((crop, origin), [])])
    monkeypatch.setattr(weather_alert, "rain_outlook", lambda mandi: RAIN.get(mandi))
    yield


@pytest.fixture
def results_without(tmp_path, monkeypatch):
    """Return a function that copies the fixture CSVs minus the named files and points the tools at them."""
    def make(*missing):
        folder = tmp_path / "results"
        folder.mkdir(exist_ok=True)
        for f in FIXTURES.iterdir():
            if f.name not in missing:
                shutil.copy(f, folder / f.name)
        point_results_to(monkeypatch, folder)
        return folder
    return make


def ask(message, lang="en", history=None, **kw):
    """run_chat with a fresh client id each time (the rate limiter is per IP)."""
    ask.n += 1
    return chat_engine.run_chat(message, history or [], f"test-{ask.n}", lang=lang, **kw)


ask.n = 0
