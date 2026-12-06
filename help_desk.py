"""
help_desk.py
============
Two kinds of questions that are about the bot itself or the mandi system, not about a price (2026-12-07):

  asks_paperwork(message) -> "payment" | "dispute" | "jform" | "enam" | "papers" | None
      "paisa kab milega", "ਆੜ੍ਹਤੀ ਨੇ ਪੈਸੇ ਨਹੀਂ ਦਿੱਤੇ", "J-form kya hai", "eNAM pe kaise bechun".
      The chat has no mandi payment rules, so the answer is one honest line + who to ask
      (mandi office / Punjab Mandi Board / Kisan Call Centre) + a chip back to prices. Never a rule or a timeline.

  asks_trust(message) -> "source" | "accuracy" | "horizon" | "certain" | None
      "ye rate kahan se aaye", "tumhara andaza kitna sahi", "agle mahine ka rate", "ਕੀ ਇਹ ਭਾਅ ਪੱਕਾ ਹੈ?".

  tool_get_data_info() -> where prices and estimates come from, the saved history's dates and the
      model's error by horizon (results/, read-only). No LLM, no network.
"""

from __future__ import annotations

import re

PAY = ["paisa", "paise", "paisey", "pese", "payment", "pement", "bhugtan", "bhugtaan", "पैसा", "पैसे", "भुगतान",
       "ਪੈਸਾ", "ਪੈਸੇ", "ਅਦਾਇਗੀ", "ਭੁਗਤਾਨ"]
PAY_WHEN = ["kab", "when", "kitne din", "kitne dino", "how long", "कब", "कितने दिन", "ਕਦੋਂ", "ਕਿੰਨੇ ਦਿਨ"]
PAY_GET = ["milega", "milenge", "milta", "milte", "aayega", "aayenge", "aata", "aate", "dega", "denge", "account",
           "khate", "khaate", "get paid", "receive", "मिलेगा", "मिलेंगे", "मिलता", "मिलते", "आएगा", "आएंगे", "देगा",
           "देंगे", "खाते", "ਮਿਲੇਗਾ", "ਮਿਲਣਗੇ", "ਮਿਲਦੇ", "ਆਉਣਗੇ", "ਆਵੇਗਾ", "ਦੇਵੇਗਾ", "ਖਾਤੇ"]
PAY_RULES = ["payment rule", "payment niyam", "bhugtan niyam", "भुगतान नियम", "ਭੁਗਤਾਨ ਨਿਯਮ"]
NOT_PAID = ["nahi diye", "nahi diya", "nahi di", "nahin diye", "nahi mile", "nahi mila", "nahi aaye", "nahi aaya",
            "rok liye", "rok liya", "not paid", "didn't pay", "did not pay", "not received", "नहीं दिए", "नहीं दिया",
            "नहीं मिले", "नहीं मिला", "नहीं आए", "रोक लिए", "ਨਹੀਂ ਦਿੱਤੇ", "ਨਹੀਂ ਦਿੱਤਾ", "ਨਹੀਂ ਮਿਲੇ", "ਨਹੀਂ ਮਿਲਿਆ",
            "ਨਹੀਂ ਆਏ", "ਨੀ ਦਿੱਤੇ", "ਰੋਕ ਲਏ"]
CHEAT = ["dhokha", "dhoka", "fraud", "cheat", "thagi", "thag liya", "धोखा", "ठगी", "ठग लिया", "ਧੋਖਾ", "ਠੱਗੀ", "ਠੱਗ ਲਿਆ"]
TRADER = ["arhtiya", "arhatiya", "aadhti", "aarhti", "arhti", "vyapari", "byapari", "trader", "dealer", "buyer",
          "आढ़ती", "आढ़तिया", "व्यापारी", "ਆੜ੍ਹਤੀ", "ਆੜਤੀ", "ਵਪਾਰੀ", "mandi", "मंडी", "ਮੰਡੀ"]
JFORM = ["j-form", "j form", "jform", "j farm", "j-farm", "जे फॉर्म", "जे-फॉर्म", "जे फार्म", "ਜੇ ਫਾਰਮ", "ਜੇ-ਫਾਰਮ",
         "ਜੇ ਫ਼ਾਰਮ", "ਜੇ-ਫ਼ਾਰਮ", "rasid", "raseed", "receipt", "parchi", "रसीद", "पर्ची", "ਰਸੀਦ", "ਪਰਚੀ"]
ENAM = ["enam", "e-nam", "e nam", "ई-नाम", "ई नाम", "ਈ-ਨਾਮ", "ਈ ਨਾਮ", "online mandi", "online bech", "online sell",
        "ऑनलाइन बेच", "ऑनलाइन मंडी", "ਆਨਲਾਈਨ ਵੇਚ", "ਆਨਲਾਈਨ ਮੰਡੀ"]
PAPERS = ["license", "licence", "registration", "register", "panjikaran", "documents", "document", "kagaz", "kaagaz",
          "kagzat", "paperwork", "लाइसेंस", "पंजीकरण", "रजिस्ट्रेशन", "कागज़", "कागज", "ਲਾਇਸੈਂਸ", "ਰਜਿਸਟ੍ਰੇਸ਼ਨ",
          "ਕਾਗਜ਼", "ਕਾਗ਼ਜ਼"]
WAIT = ["ruk", "wait", "rok ke", "रुक", "ਰੁਕ", "ਉਡੀਕ"]

SOURCE = ["kahan se", "come from", "comes from", "kahaan se", "kidhar se", "where do you get", "where does", "where do these", "where are these",
          "where is this", "which source", "source", "kaun sa data", "kis data", "कहाँ से", "कहां से", "किधर से", "स्रोत",
          "ਕਿੱਥੋਂ", "ਕਿਥੋਂ", "ਕਿੱਥੋਂ ਆ", "ਸਰੋਤ"]
SOURCE_OF = ["rate", "bhav", "bhaav", "daam", "price", "data", "jankari", "jaankari", "aankde", "figures", "numbers",
             "ye", "yeh", "these", "this", "भाव", "दाम", "रेट", "डेटा", "जानकारी", "ये", "यह", "ਭਾਅ", "ਰੇਟ", "ਡਾਟਾ",
             "ਡੇਟਾ", "ਜਾਣਕਾਰੀ", "ਇਹ"]
ACC_STRONG = ["kitna sahi", "kitne sahi", "kitni sahi", "kitna sach", "kitna accurate", "how accurate", "accuracy",
              "accurate", "how correct", "how right", "sahi hota", "sahi nikalta", "galat hota", "kitna galat",
              "error kitna", "galti kitni", "कितना सही", "कितने सही", "कितनी सही", "सटीक", "सही होता", "ग़लत होता",
              "गलत होता", "ਕਿੰਨਾ ਸਹੀ", "ਕਿੰਨੇ ਸਹੀ", "ਕਿੰਨੀ ਸਹੀ", "ਸਹੀ ਹੁੰਦਾ", "ਗਲਤ ਹੁੰਦਾ", "ਗ਼ਲਤ ਹੁੰਦਾ"]
ACC_WEAK = ["bharosa", "bharose", "reliable", "trust", "भरोसा", "भरोसे", "ਭਰੋਸਾ", "ਭਰੋਸੇ"]
ACC_OF = ["andaza", "andaaza", "anuman", "forecast", "prediction", "estimate", "tumhara", "tumhare", "aapka", "aapke",
          "your", "bot", "rate", "bhav", "अंदाज़ा", "अंदाजा", "अनुमान", "तुम्हारा", "तुम्हारे", "आपका", "आपके", "भाव",
          "ਅੰਦਾਜ਼ਾ", "ਅੰਦਾਜਾ", "ਅਨੁਮਾਨ", "ਤੁਹਾਡਾ", "ਤੁਹਾਡੇ", "ਭਾਅ"]
LATER = ["agle mahine", "agla mahina", "agle mahene", "next month", "agle saal", "agla saal", "next year",
         "do mahine", "teen mahine", "chhe mahine", "6 mahine", "3 mahine", "2 mahine", "mahine baad", "mahine bad",
         "months later", "month later", "in a month", "अगले महीने", "अगला महीना", "अगले साल", "महीने बाद",
         "ਅਗਲੇ ਮਹੀਨੇ", "ਅਗਲਾ ਮਹੀਨਾ", "ਅਗਲੇ ਸਾਲ", "ਮਹੀਨੇ ਬਾਅਦ", "ਮਹੀਨੇ ਤੱਕ"]
PRICE = ["rate", "bhav", "bhaav", "bhao", "daam", "price", "kimat", "keemat", "भाव", "दाम", "रेट", "कीमत", "ਭਾਅ",
         "ਰੇਟ", "ਕੀਮਤ", "ਮੁੱਲ"]
WILL = ["hoga", "hogi", "rahega", "rahegi", "will be", "going to", "kya hoga", "forecast", "होगा", "होगी", "रहेगा",
        "ਹੋਵੇਗਾ", "ਹੋਵੇਗੀ", "ਰਹੇਗਾ", "ਹੋਊ"]
SURE = ["pakka", "pakki", "pakke", "guarantee", "guaranteed", "sure hai", "are you sure", "confirm hai", "पक्का",
        "पक्की", "गारंटी", "ਪੱਕਾ", "ਪੱਕੀ", "ਪੱਕੇ", "ਗਾਰੰਟੀ"]
SURE_OF = PRICE + ["ye", "yeh", "this", "these", "ये", "यह", "ਇਹ", "data", "andaza", "अंदाज़ा", "ਅੰਦਾਜ਼ਾ"]
SELLING = ["bech", "vech", "sell", "बेच", "ਵੇਚ"]


def _low(message: str) -> str:
    from chat_scope import normalize_text
    return normalize_text(message or "").replace("’", "'")


def _has(text: str, w: str) -> bool:
    if w.isascii():
        return re.search(r"(?<![a-z])" + re.escape(w) + (r"(?![a-z])" if len(w) <= 2 else ""), text) is not None
    return w in text


def _any(text, words) -> bool:
    return any(_has(text, w) for w in words)


def asks_paperwork(message: str):
    low = _low(message)
    if _any(low, ENAM):
        return "enam"
    if _any(low, JFORM):
        return "jform"
    pay = _any(low, PAY)
    if pay and _any(low, NOT_PAID) or (_any(low, CHEAT) and _any(low, TRADER)):
        return "dispute"
    if (pay and _any(low, PAY_WHEN) and _any(low, PAY_GET) and not _any(low, WAIT)) or _any(low, PAY_RULES):
        return "payment"
    if _any(low, PAPERS) and not _any(low, PRICE):
        return "papers"
    return None


def asks_trust(message: str):
    low = _low(message)
    if _any(low, SOURCE) and _any(low, SOURCE_OF) and not _any(low, SELLING):
        return "source"
    if _any(low, ACC_STRONG) or (_any(low, ACC_WEAK) and _any(low, ACC_OF)):
        return "accuracy"
    if _any(low, LATER) and (_any(low, PRICE) or _any(low, WILL)) and not _any(low, SELLING + WAIT):
        return "horizon"
    if _any(low, SURE) and _any(low, SURE_OF):
        return "certain"
    return None


def tool_get_data_info() -> dict:
    """Where the prices and estimates come from, the saved history's dates and the model error by horizon."""
    from chat_scope import get_data_source
    out = {"prices_source": "Agmarknet (Government of India) daily mandi reports via data.gov.in",
           "live": "today's prices are fetched from Agmarknet when asked; each price carries its own date",
           "data_source": get_data_source(), "history_from": None, "history_to": None,
           "model": None, "error_by_horizon": {}}
    try:
        import price_trend
        dates = [d for series in price_trend._real_history().values() for d in series]
        if dates:
            out["history_from"], out["history_to"] = min(dates).isoformat(), max(dates).isoformat()
    except Exception:  # no saved history: the answer leaves the dates out
        pass
    try:
        from chat_engine import tool_get_model_info
        info = tool_get_model_info()
        if "error" not in info:
            out["model"] = info.get("best_model")
    except Exception:
        pass
    try:
        import sell_advisor
        for h in (1, 3, 7):
            e = sell_advisor.model_error(h)
            if e and e.get("horizon_days") == h:
                out["error_by_horizon"][h] = e["mape_pct"]
            elif e and out.get("overall_error_pct") is None:
                out["overall_error_pct"] = e["mape_pct"]   # no per-horizon table: the overall test error
    except Exception:
        pass
    out["max_forecast_days"] = 7
    return out
