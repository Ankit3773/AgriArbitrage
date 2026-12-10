"""
Distance questions (2026-12-10): "how far / kitni door / ਕਿੰਨੀ ਦੂਰ / दूरी" between two mandis.

  * classified as cost/distance, never as a price overview of the place named
  * the km in the reply is the same as config.get_distance_km(use_osrm=False), the function the
    dashboard tables (results/ CSVs) are built from, and the same km the freight quote uses
  * no origin named -> Amritsar is assumed and said
"""
import pytest

import cost_model
import intent_router as ir
from config import get_distance_km
from conftest import ask


@pytest.mark.parametrize("msg,lang", [
    ("what is the distance from Amritsar to Delhi?", "en"),
    ("how far is Delhi from Amritsar", "en"),
    ("Amritsar se Delhi kitni door hai", "hi"),
    ("अमृतसर से दिल्ली की दूरी कितनी है", "hi"),
    ("ਅੰਮ੍ਰਿਤਸਰ ਤੋਂ ਦਿੱਲੀ ਕਿੰਨੀ ਦੂਰ ਹੈ", "pa"),
])
def test_distance_question_gives_km(msg, lang):
    f = ir.understand(msg, [], lang, None)
    assert (f["intent"], f["sub"]) == ("cost", "distance")
    r = ask(msg, lang=lang)
    km = get_distance_km("Amritsar", "Delhi", use_osrm=False)
    assert f"{km}" in r["reply"]
    assert "get_distance" in r["tools_used"]
    assert "get_mandi_overview" not in r["tools_used"]


def test_distance_without_origin_assumes_amritsar():
    r = ask("Delhi kitne km hai", lang="en")
    assert str(get_distance_km("Amritsar", "Delhi", use_osrm=False)) in r["reply"]
    assert "Amritsar" in r["reply"]


def test_distance_list_from_one_mandi():
    r = ask("distance from Jalandhar", lang="en")
    for m in ("Delhi", "Chandigarh", "Jaipur"):
        assert f"{m} {get_distance_km('Jalandhar', m, use_osrm=False)} km" in r["reply"]


def test_freight_quote_uses_same_km_as_dashboard():
    q = cost_model.tool_transport_quote(25, "Amritsar", "Delhi")
    assert q["distance_km"] == get_distance_km("Amritsar", "Delhi", use_osrm=False)
    d = cost_model.tool_get_distance("Ludhiana", "Jaipur")
    assert d["distance_km"] == get_distance_km("Ludhiana", "Jaipur", use_osrm=False)
    assert d["freight_rs_per_qtl"] == round(d["distance_km"] * 0.22, 2)


def test_price_question_with_two_mandis_is_not_distance():
    f = ir.understand("Delhi mein aloo ka bhav kya hai", [], "hi", None)
    assert f["sub"] != "distance"
