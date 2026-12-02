"""
Real-data mode (main_real.py): progress_summary.txt says "Data source : real" and
results/real_data_exclusions.csv lists crop x mandi series with too little real data.

* An excluded series (Wheat at Amritsar) never gets a bare "no data": the bot says so once and
  answers with the nearest mandis that have data, with their distance (nearest_mandi.py).
* Supported series answer as usual, with no "demo data" wording and a real-data card.
"""
import shutil

import pytest

from conftest import FIXTURES, ask, point_results_to

EXCLUSIONS = """crop,mandi,first_date,last_date,days_with_price,pct_missing_since_2024,excluded,reason
Potato,Amritsar,2023-01-02,2026-11-28,1197,16.7,False,
Potato,Phagwara,2025-11-01,2026-11-27,316,70.3,True,only 316 days of real prices (< 365)
Onion,Phagwara,2025-11-01,2026-11-27,315,70.4,True,only 315 days of real prices (< 365)
Tomato,Phagwara,2025-11-01,2026-11-26,299,71.9,True,only 299 days of real prices (< 365)
Wheat,Amritsar,2023-04-13,2026-05-25,158,88.9,True,only 158 days of real prices (< 365)
Wheat,Jalandhar,2023-04-15,2026-05-08,116,91.2,True,only 116 days of real prices (< 365)
Wheat,Ludhiana,2023-04-09,2026-07-31,140,90.3,True,only 140 days of real prices (< 365)
Wheat,Phagwara,,,0,100.0,True,only 0 days of real prices (< 365)
Wheat,Chandigarh,,,0,100.0,True,only 0 days of real prices (< 365)
Wheat,Delhi,2023-01-01,2026-11-27,1060,26.7,False,
Wheat,Jaipur,2023-01-01,2026-11-28,1201,14.7,False,
"""


@pytest.fixture
def real_results(tmp_path, monkeypatch):
    folder = tmp_path / "results"
    folder.mkdir()
    for f in FIXTURES.iterdir():
        shutil.copy(f, folder / f.name)
    summary = (folder / "progress_summary.txt").read_text(encoding="utf-8")
    summary = summary.replace("Data source : synthetic", "Data source : real")
    assert "Data source : real" in summary
    (folder / "progress_summary.txt").write_text(summary, encoding="utf-8")
    (folder / "real_data_exclusions.csv").write_text(EXCLUSIONS, encoding="utf-8")
    point_results_to(monkeypatch, folder)
    return folder


EXCLUDED = [
    ("Wheat in Amritsar?", "en", ["don't have reliable Wheat prices for Amritsar", "Nearest with data: Delhi",
                                  "436 km", "Jaipur"]),
    ("Where should I sell wheat from Ludhiana?", "en", ["Ludhiana", "Nearest with data: Delhi", "Jaipur"]),
    ("Where should I sell 10 quintal onion from Phagwara?", "en", ["Phagwara", "Nearest with data: Jalandhar",
                                                                   "for 10 quintal"]),
    ("अमृतसर में गेहूं?", "hi", ["भरोसेमंद भाव नहीं", "गेहूं", "दिल्ली", "जयपुर", "किमी"]),
    ("ਅੰਮ੍ਰਿਤਸਰ ਵਿੱਚ ਕਣਕ?", "pa", ["ਭਰੋਸੇਯੋਗ ਭਾਅ ਨਹੀਂ", "ਕਣਕ", "ਦਿੱਲੀ", "ਜੈਪੁਰ", "ਕਿਲੋਮੀਟਰ"]),
]


@pytest.mark.parametrize("msg,lang,words", EXCLUDED)
def test_excluded_series_falls_back_to_nearest(real_results, msg, lang, words):
    r = ask(msg, lang)
    assert r["provider"] == "nearest"
    assert r["tools_used"] == ["get_nearest_mandi_options"]
    assert r["data_source"] == "real"
    for w in words:
        assert w in r["reply"], (w, r["reply"])


def test_amritsar_wheat_100_qtl_repeat_never_says_no_data(real_results):
    """The reported bug: 100 qtl wheat from Amritsar, asked again, must keep giving the nearest mandi."""
    history = []
    for msg, lang in [("I want to sell 100 quintal wheat from Amritsar", "en"), ("100 quintal", "en"),
                      ("nearest mandi?", "en"), ("अमृतसर से 100 क्विंटल गेहूं बेचना है", "hi")]:
        r = ask(msg, lang, history=history)
        assert r["provider"] == "nearest", (msg, r["reply"])
        assert "Not enough real Agmarknet data" not in r["reply"]
        assert "100" in r["reply"] and ("km" in r["reply"] or "किमी" in r["reply"])
        history += [{"role": "user", "content": msg}, {"role": "assistant", "content": r["reply"]}]
    res = r["tool_results"][0]["result"]
    near = res["nearest"][0]
    # every number in the reply comes from the tool: Delhi forecast less costs, x 100 quintal
    assert near["name"] == "Delhi" and near["distance_km"] == 436
    assert near["total_net_rs"] == round(near["net_per_qtl"] * 100, 2)


def test_nearest_uses_live_markets_in_every_district(real_results, monkeypatch):
    """Live rows from any district (not only config.py mandis) are placed by coordinates."""
    import live_prices
    from datetime import date
    today = date.today().strftime("%d/%m/%Y")
    rows = [{"market": "Tarantaran APMC", "district": "Tarntaran", "state": "Punjab", "variety": "Dara",
             "min_price_rs_qtl": 2400.0, "max_price_rs_qtl": 2500.0, "modal_price_rs_qtl": 2450.0,
             "arrival_date": today, "config_mandi": None}]
    monkeypatch.setattr(live_prices, "get_live_region_rows",
                        lambda crop, states: {"rows": rows, "failed_states": [], "api_ok": True})
    r = ask("Sell 100 quintal wheat from Amritsar")
    assert "Nearest with data: Tarantaran APMC (Tarntaran district, Punjab), ~25 km" in r["reply"]
    assert "today's real price" in r["reply"] and "₹2,450" in r["reply"]


def test_nearest_mandi_question_with_data(real_results):
    r = ask("nearest mandi for onion from Amritsar")
    assert r["provider"] == "nearest"
    assert "Nearest mandis with Onion prices, measured from Amritsar" in r["reply"]
    assert "Nearest with data: Jalandhar, 80 km" in r["reply"]


def test_mere_paas_is_not_a_nearest_question(real_results):
    r = ask("मेरे पास 10 क्विंटल प्याज है, अमृतसर से कहाँ बेचूं?", "hi")
    assert r["provider"] != "nearest"


def test_excluded_series_in_farmer_mode(real_results):
    r = ask("Where should I sell 10 quintal Wheat from Amritsar?",
            form={"crop": "Wheat", "quantity_qtl": 10, "origin_mandi": "Amritsar"})
    assert r["provider"] == "nearest"
    assert not r.get("card")
    assert "Nearest with data: Delhi" in r["reply"] and "for 10 quintal" in r["reply"]


def test_supported_series_has_no_demo_labels(real_results):
    r = ask("Where should I sell 10 quintal onion from Amritsar?")
    assert r["provider"] != "scope"
    assert r["tools_used"]
    assert r["data_source"] == "real"
    low = r["reply"].lower()
    assert "demo" not in low and "synthetic" not in low
    if r.get("card"):
        assert r["card"]["data_source"] == "real"


def test_wheat_at_delhi_still_answers(real_results):
    r = ask("Wheat price in Delhi?")
    assert r["provider"] != "scope"
    assert "demo" not in r["reply"].lower()


def test_synthetic_mode_has_no_exclusions():
    # fixtures say "Data source : synthetic": every config.py series is answered as before
    r = ask("Wheat in Amritsar?")
    assert r["provider"] != "scope"
