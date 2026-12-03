"""
Crops and mandis outside config.py (rule 9) get a polite "not supported yet"
reply in the farmer's language that lists what IS supported. No tool runs and
no card is returned.
"""
import pytest

from conftest import ask

POLITE = {"en": "not supported yet", "hi": "उपलब्ध नहीं", "pa": "ਉਪਲਬਧ ਨਹੀਂ"}
LISTS = {  # a word from the supported list in each language
    "en": ["Potato", "Amritsar", "Jaipur"],
    "hi": ["आलू", "अमृतसर", "जयपुर"],
    "pa": ["ਆਲੂ", "ਅੰਮ੍ਰਿਤਸਰ", "ਜੈਪੁਰ"],
}

CASES = [
    ("Where should I sell rice from Amritsar?", "en", "Rice"),
    ("garlic price in Delhi", "en", "Garlic"),
    ("Sell 10 quintal onion in Mumbai?", "en", "Mumbai"),
    ("chawal kahan bechu?", "hi", "Rice"),
    ("लहसुन का भाव क्या है?", "hi", "लहसुन"),
    ("मुंबई में प्याज कितने का बिकेगा?", "hi", "मुंबई"),
    ("ਝੋਨਾ ਕਿੱਥੇ ਵੇਚਾਂ?", "pa", "ਝੋਨਾ"),
    ("ਮੁੰਬਈ ਵਿੱਚ ਆਲੂ ਦਾ ਭਾਅ?", "pa", "ਮੁੰਬਈ"),
    ("ਪਟਿਆਲਾ ਤੋਂ ਕਣਕ ਕਿੱਥੇ ਵੇਚਾਂ?", "pa", "ਪਟਿਆਲਾ"),
]


@pytest.mark.parametrize("msg,lang,name", CASES)
def test_polite_unsupported_reply(msg, lang, name):
    r = ask(msg, lang)
    assert r["provider"] == "scope"
    assert r["tools_used"] == []
    assert not r.get("card")
    assert POLITE[lang] in r["reply"]
    assert name in r["reply"]
    for word in LISTS[lang]:
        assert word in r["reply"]


@pytest.mark.parametrize("lang", ["en", "hi", "pa"])
def test_unsupported_in_llm_mode_too(lang, monkeypatch):
    """The scope guard runs before any provider, so it holds with LLM keys set as well."""
    monkeypatch.setenv("DEMO_MODE", "0")
    monkeypatch.setenv("SELL_ADVICE_LLM", "1")  # selling questions to the LLM (opt-in since 2026-12-03)
    import llm_provider

    def boom(*a, **k):
        raise AssertionError("no provider may be called for an unsupported crop")
    monkeypatch.setattr(llm_provider, "chat_with_tools", boom)
    r = ask({"en": "rice price?", "hi": "धान का भाव?", "pa": "ਝੋਨੇ ਦਾ ਭਾਅ?"}[lang], lang)
    assert r["provider"] == "scope"
    assert POLITE[lang] in r["reply"]


@pytest.mark.parametrize("lang", ["en", "hi", "pa"])
def test_farmer_form_rejects_unsupported(lang):
    r = ask("form", lang, form={"crop": "Rice", "quantity_qtl": 10, "origin_mandi": "Amritsar"})
    assert r["provider"] == "scope"
    assert r["card"] is None
    assert POLITE[lang] in r["reply"]
    r = ask("form", lang, form={"crop": "Potato", "quantity_qtl": 10, "origin_mandi": "Mumbai"})
    assert r["provider"] == "scope" and "Mumbai" in r["reply"]


def test_mixed_supported_and_unsupported_crop_is_answered():
    r = ask("I grow rice and onion, where should I sell 10 quintal onion from Amritsar?")
    assert r["provider"] == "offline"
    assert r["card"]["crop"] == "Onion"
