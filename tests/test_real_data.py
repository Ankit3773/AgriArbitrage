"""
Real-data mode (main_real.py): progress_summary.txt says "Data source : real" and
results/real_data_exclusions.csv lists crop x mandi series with too little real data.

* An excluded series (Wheat at Amritsar) never gets a bare "no data": the nearby fallback chain
  (nearest_mandi.py) answers with district markets, nearest mandis with data and, for wheat, MSP.
  More cases in test_nearby_fallback.py.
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
    ("Wheat in Amritsar?", "en", ["Amritsar: no current Wheat trade (last ₹2,590 on 25 May 2026, Majitha APMC)",
                                  "Delhi", "Jaipur", "MSP"]),
    ("Where should I sell wheat from Ludhiana?", "en", ["Ludhiana: no current Wheat trade", "Jagraon APMC",
                                                        "Delhi"]),
    ("Where should I sell 10 quintal onion from Phagwara?", "en", ["Phagwara", "Jalandhar", "for 10 quintal"]),
    ("अमृतसर में गेहूं?", "hi", ["अमृतसर: अभी गेहूं का कारोबार नहीं", "दिल्ली", "जयपुर", "MSP"]),
    ("ਅੰਮ੍ਰਿਤਸਰ ਵਿੱਚ ਕਣਕ?", "pa", ["ਅੰਮ੍ਰਿਤਸਰ: ਹਾਲੇ ਕਣਕ ਦਾ ਵਪਾਰ ਨਹੀਂ", "ਦਿੱਲੀ", "ਜੈਪੁਰ", "MSP"]),
]


@pytest.mark.parametrize("msg,lang,words", EXCLUDED)
def test_excluded_series_falls_back_to_nearby(real_results, msg, lang, words):
    r = ask(msg, lang)
    assert "get_nearby_options" in r["tools_used"]
    assert r["data_source"] == "real"
    assert r["card"]["type"] == "nearby"
    for w in words:
        assert w in r["reply"], (w, r["reply"])


def test_excluded_series_in_farmer_mode(real_results):
    r = ask("Where should I sell 10 quintal Wheat from Amritsar?",
            form={"crop": "Wheat", "quantity_qtl": 10, "origin_mandi": "Amritsar"})
    assert r["tools_used"] == ["get_nearby_options"]
    assert r["card"]["type"] == "nearby"
    assert "for 10 quintal" in r["reply"]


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
