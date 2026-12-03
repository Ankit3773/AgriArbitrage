"""
msp_data.py
===========
Official reference values for the chat, read from msp_official.json (2026-12-03):

  * MSP per crop, only as saved from the DES "Minimum Support Price (Marketing Season-wise)" statement
    (desagri.gov.in), each with its season and source. A crop that is not saved is answered with
    "not in the statement I have saved", never with a number from memory.
  * Wheat procurement season (starts in April, bulk done by June) with the PTI reports it comes from.
  * Kisan Call Centre number (mkisan.gov.in).

This file replaces the wheat MSP constant that lived in nearest_mandi.py: nearest_mandi.WHEAT_MSP_* are now
read from here, so there is one copy. config.py's older 2,275 is not used by the chat (config.py is read-only).
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

DATA_PATH = Path(__file__).resolve().parent / "msp_official.json"

# Crops Punjab farmers ask MSP for: canonical name -> words (English, Hinglish, Hindi, Punjabi).
MSP_CROP_WORDS = {
    "Wheat": ["wheat", "gehun", "gehu", "gehoon", "kanak", "गेहूं", "गेहूँ", "गेंहू", "ਕਣਕ"],
    "Paddy": ["paddy", "rice", "dhaan", "dhan", "jhona", "jhone", "chawal", "धान", "चावल", "ਝੋਨਾ", "ਝੋਨੇ", "ਚੌਲ"],
    "Maize": ["maize", "corn", "makki", "makka", "मक्का", "मक्की", "ਮੱਕੀ"],
    "Cotton": ["cotton", "kapas", "narma", "kapah", "कपास", "नरमा", "ਨਰਮਾ", "ਨਰਮੇ", "ਕਪਾਹ"],
    "Mustard": ["mustard", "sarson", "sarso", "rapeseed", "सरसों", "सरसो", "ਸਰ੍ਹੋਂ", "ਸਰੋਂ"],
    "Gram": ["gram", "chana", "chole", "चना", "ਛੋਲੇ", "ਚਣੇ"],
    "Barley": ["barley", "jau", "जौ", "ਜੌਂ"],
    "Moong": ["moong", "mung", "मूंग", "मूँग", "ਮੂੰਗੀ", "ਮੂੰਗ"],
    "Masur": ["masur", "masoor", "lentil", "मसूर", "ਮਸਰ", "ਮਸੂਰ"],
    "Sunflower": ["sunflower", "surajmukhi", "सूरजमुखी", "ਸੂਰਜਮੁਖੀ"],
    "Bajra": ["bajra", "pearl millet", "बाजरा", "ਬਾਜਰਾ"],
    "Sugarcane": ["sugarcane", "ganna", "गन्ना", "ਗੰਨਾ"],
    "Potato": ["potato", "aloo", "alu", "आलू", "ਆਲੂ"],
    "Onion": ["onion", "pyaz", "pyaaz", "piaz", "प्याज", "ਪਿਆਜ਼", "ਪਿਆਜ"],
    "Tomato": ["tomato", "tamatar", "टमाटर", "ਟਮਾਟਰ"],
}
MSP_CROP_NAMES = {
    "hi": {"Paddy": "धान", "Maize": "मक्का", "Cotton": "कपास", "Mustard": "सरसों", "Gram": "चना", "Barley": "जौ",
           "Moong": "मूंग", "Masur": "मसूर", "Sunflower": "सूरजमुखी", "Bajra": "बाजरा", "Sugarcane": "गन्ना"},
    "pa": {"Paddy": "ਝੋਨੇ", "Maize": "ਮੱਕੀ", "Cotton": "ਨਰਮੇ", "Mustard": "ਸਰ੍ਹੋਂ", "Gram": "ਛੋਲੇ", "Barley": "ਜੌਂ",
           "Moong": "ਮੂੰਗੀ", "Masur": "ਮਸਰ", "Sunflower": "ਸੂਰਜਮੁਖੀ", "Bajra": "ਬਾਜਰਾ", "Sugarcane": "ਗੰਨਾ"},
}

_FALLBACK = {"msp": {"statement": {}, "crops": {}}, "procurement": {}, "helplines": {}}
_cache: dict = {}


def load() -> dict:
    """The saved reference data (cached; a missing or broken file gives an empty set, never an error)."""
    if "data" not in _cache:
        try:
            _cache["data"] = json.loads(DATA_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            logging.error(f"[msp_data] {DATA_PATH.name} unreadable: {e}")
            _cache["data"] = _FALLBACK
    return _cache["data"]


def statement() -> dict:
    return (load().get("msp") or {}).get("statement") or {}


def msp_for(crop: str | None) -> dict | None:
    """{crop, msp_rs_qtl, season, source, ...} if the crop's MSP is saved, else None."""
    row = ((load().get("msp") or {}).get("crops") or {}).get(crop or "")
    if not row or row.get("msp_rs_qtl") is None:
        return None
    return dict(row, crop=crop)


def saved_crops() -> list:
    return [c for c in ((load().get("msp") or {}).get("crops") or {}) if msp_for(c)]


def procurement(crop: str = "Wheat") -> dict | None:
    return (load().get("procurement") or {}).get(crop)


def kcc_number() -> str:
    return ((load().get("helplines") or {}).get("kisan_call_centre") or {}).get("number") or "1800-180-1551"


def find_msp_crop(message: str) -> str | None:
    """The crop an MSP question is about (any crop in MSP_CROP_WORDS), else None."""
    low = str(message or "").lower()
    for crop, words in MSP_CROP_WORDS.items():
        for w in words:
            if w.isascii():
                if re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", low):
                    return crop
            elif w in low:
                return crop
    return None


def crop_name(crop: str, lang: str) -> str:
    if crop in MSP_CROP_NAMES.get(lang, {}):
        return MSP_CROP_NAMES[lang][crop]
    from chat_scope import local_name
    return local_name(crop, lang)


def tool_get_msp(crop: str = "Wheat") -> dict:
    """MSP of one crop from the saved DES statement, the procurement season (wheat) and the sources."""
    c = find_msp_crop(crop) or str(crop or "").strip().title()
    st = statement()
    out = {"crop": c, "statement": {k: st.get(k) for k in ("title", "publisher", "file_url", "as_on", "downloaded")}}
    m = msp_for(c)
    if m:
        out.update(available=True, msp_rs_qtl=m["msp_rs_qtl"], season=m.get("season"), source=m.get("source"),
                   from_des_statement=bool(m.get("from_des_statement")))
    else:
        out.update(available=False, saved_crops=saved_crops(),
                   message=f"{c} MSP is not in the statement saved by the chat. Do not give a number.")
    p = procurement(c)
    if p:
        out["procurement"] = {"summary": p.get("summary"), "start_month": p.get("start_month"),
                              "bulk_end_month": p.get("bulk_end_month"),
                              "sources": [{"publisher": s.get("publisher"), "date": s.get("date"), "url": s.get("url")}
                                          for s in p.get("sources") or []]}
    return out
