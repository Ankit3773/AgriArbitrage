"""
Official facts in the chat (2026-12-03): MSP only from msp_official.json (DES statement), wheat procurement
season with its source, out-of-scope = one line + Kisan Call Centre + a prices chip, and honest "not in our
data" for arhtiya commission, mandi timings and holidays. Offline (DEMO_MODE), all 3 languages.
"""

import json
import re

import pytest

import msp_data
import nearest_mandi as nm
from conftest import ask

KCC = "1800-180-1551"
REMEMBERED = re.compile(r"2,?369|2,?389|2,?300|2,?225|6,?200|5,?950|7,?710")   # MSPs a model might "remember"


def test_data_file_has_sources():
    data = json.loads(msp_data.DATA_PATH.read_text(encoding="utf-8"))
    st = data["msp"]["statement"]
    assert "desagri.gov.in" in st["page_url"] and "as_on" in st
    for crop, row in data["msp"]["crops"].items():
        assert row["msp_rs_qtl"] and row["season"] and row["source"], crop
    for s in data["procurement"]["Wheat"]["sources"]:
        assert s["url"].startswith("https://") and s["date"]
    assert data["helplines"]["kisan_call_centre"]["number"] == KCC


def test_one_copy_of_the_wheat_msp():
    w = msp_data.msp_for("Wheat")
    assert nm.WHEAT_MSP_RS_QTL == w["msp_rs_qtl"] == 2585
    assert nm.WHEAT_MSP_SEASON == w["season"]
    assert nm.WHEAT_PROCUREMENT_MONTHS == (4, 6)
    src = open(nm.__file__, encoding="utf-8").read()
    assert "2585" not in src and "2,585" not in src


def test_tool_get_msp():
    assert msp_data.tool_get_msp("gehun")["msp_rs_qtl"] == 2585
    p = msp_data.tool_get_msp("dhaan")
    assert p["crop"] == "Paddy" and p["available"] is False and "msp_rs_qtl" not in p


def test_find_msp_crop():
    assert msp_data.find_msp_crop("dhaan ka MSP") == "Paddy"
    assert msp_data.find_msp_crop("ਸਰ੍ਹੋਂ ਦਾ MSP") == "Mustard"
    assert msp_data.find_msp_crop("chanakya") is None          # word match, not a substring


WHEAT = [("What is the MSP of wheat?", "en"), ("gehun ka MSP kitna hai", "hi"), ("ਕਣਕ ਦਾ MSP ਕਿੰਨਾ ਹੈ?", "pa")]


@pytest.mark.parametrize("msg,lang", WHEAT)
def test_wheat_msp_from_file(msg, lang):
    r = ask(msg, lang)
    assert "₹2,585" in r["reply"] and "RMS 2026-27" in r["reply"]
    assert "get_msp" in r["tools_used"]


NOT_SAVED = [("What is MSP of paddy?", "en", "Paddy"), ("dhaan ka MSP kitna hai", "hi", "धान"),
             ("ਝੋਨੇ ਦਾ MSP ਕੀ ਹੈ", "pa", "ਝੋਨੇ"), ("maize MSP", "en", "Maize"),
             ("सरसों का MSP कितना है", "hi", "सरसों"), ("ਨਰਮੇ ਦਾ MSP", "pa", "ਨਰਮੇ")]
HONEST = {"en": "I don't have", "hi": "मेरे पास नहीं है", "pa": "ਮੇਰੇ ਕੋਲ ਨਹੀਂ ਹੈ"}


@pytest.mark.parametrize("msg,lang,name", NOT_SAVED)
def test_unsaved_crop_gets_no_number(msg, lang, name):
    r = ask(msg, lang)
    assert not REMEMBERED.search(r["reply"]), r["reply"]
    assert "₹" not in r["reply"]
    if name:
        assert name in r["reply"] and HONEST[lang] in r["reply"]
        assert KCC in r["reply"] and "desagri.gov.in" in r["reply"]


def test_saved_value_is_used_when_added(monkeypatch):
    data = json.loads(msp_data.DATA_PATH.read_text(encoding="utf-8"))
    data["msp"]["crops"]["Paddy"] = {"msp_rs_qtl": 1234, "season": "KMS test", "source": "test statement"}
    monkeypatch.setitem(msp_data._cache, "data", data)
    res = msp_data.tool_get_msp("paddy")
    assert res["available"] and res["msp_rs_qtl"] == 1234 and res["season"] == "KMS test"


PROC = [("When does wheat procurement start?", "en", ["April", "June"]),
        ("gehun ki sarkari kharid kab shuru hogi", "hi", ["अप्रैल", "जून"]),
        ("ਕਣਕ ਦੀ ਸਰਕਾਰੀ ਖਰੀਦ ਕਦੋਂ ਸ਼ੁਰੂ ਹੋਵੇਗੀ", "pa", ["ਅਪ੍ਰੈਲ", "ਜੂਨ"])]


@pytest.mark.parametrize("msg,lang,words", PROC)
def test_procurement_season_no_exact_date(msg, lang, words):
    r = ask(msg, lang)
    for w in words:
        assert w in r["reply"], r["reply"]
    assert "PTI" in r["reply"]
    assert not re.search(r"\b(1|01|10|15) (April|अप्रैल|ਅਪ੍ਰੈਲ)", r["reply"].replace("15 अप्रैल और", "").replace(
        "15 Apr and", "").replace("15 ਅਪ੍ਰੈਲ ਅਤੇ", "")), r["reply"]


OOS = [("my wheat has rust, which spray?", "en"), ("which seed is best for wheat", "en"),
       ("urea kitni daalun", "hi"), ("kisan credit card loan kaise milega", "hi"),
       ("ਫ਼ਸਲ ਬੀਮਾ ਕਿਵੇਂ ਕਰਵਾਵਾਂ", "pa"), ("ਕੋਈ ਸਰਕਾਰੀ ਯੋਜਨਾ ਦੱਸੋ", "pa")]
OOS_LINE = {"en": "only for mandi prices and selling", "hi": "सिर्फ़ मंडी भाव", "pa": "ਸਿਰਫ਼ ਮੰਡੀ ਭਾਅ"}
PRICES_CHIP = {"en": "Today's prices in", "hi": "में आज के भाव", "pa": "ਵਿੱਚ ਅੱਜ ਦੇ ਭਾਅ"}


@pytest.mark.parametrize("msg,lang", OOS)
def test_out_of_scope_kcc_and_prices_chip(msg, lang):
    r = ask(msg, lang)
    lines = r["reply"].split("\n")
    assert len(lines) == 2, r["reply"]
    assert OOS_LINE[lang] in lines[0] and KCC in lines[1]
    assert not re.search(r"\d+\s*(kg|ml|किलो|ਕਿੱਲੋ)", r["reply"])          # no made-up doses
    assert PRICES_CHIP[lang] in r["followups"][0]["text"]
    assert len({c["text"] for c in r["followups"]}) == len(r["followups"])


COMMISSION = [("what is arhtiya commission in Amritsar", "en", "not in our data"),
              ("aadhti ka commission kitna hai", "hi", "हमारे डेटा में नहीं"),
              ("ਆੜ੍ਹਤੀ ਦਾ ਕਮਿਸ਼ਨ ਕਿੰਨਾ ਹੈ", "pa", "ਸਾਡੇ ਡਾਟੇ ਵਿੱਚ ਨਹੀਂ")]


@pytest.mark.parametrize("msg,lang,words", COMMISSION)
def test_arhtiya_commission_is_honest(msg, lang, words):
    r = ask(msg, lang)
    assert words in r["reply"], r["reply"]
    assert "2.5%" not in r["reply"] and "2.5 %" not in r["reply"]


def test_mandi_fee_still_answered():
    r = ask("mandi fee kitni hai", "en")
    assert "2%" in r["reply"]


TIMING = [("mandi timings in Jalandhar", "en", "don't have"), ("is mandi closed on sunday", "en", "not in our data"),
          ("मंडी कितने बजे खुलती है", "hi", "नहीं"), ("ਮੰਡੀ ਕਿੰਨੇ ਵਜੇ ਖੁੱਲ੍ਹਦੀ ਹੈ", "pa", "ਨਹੀਂ")]


@pytest.mark.parametrize("msg,lang,words", TIMING)
def test_timings_and_holidays_are_honest(msg, lang, words):
    r = ask(msg, lang)
    assert words in r["reply"], r["reply"]
    assert not re.search(r"\d{1,2}(:\d\d)?\s*(am|pm|AM|PM|बजे|ਵਜੇ)", r["reply"]), r["reply"]
    assert "the local" in r["reply"] or lang != "en" or "Jalandhar" in r["reply"]
