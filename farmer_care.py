"""
farmer_care.py
==============
An upset farmer ("rate bahut kam hai, ghata ho gaya", "ਬਹੁਤ ਪਰੇਸ਼ਾਨ ਹਾਂ") gets (2026-12-07): one calm, respectful
line in their language, then at most 3 practical options from our tools (better mandi, wait / store with its
risk, MSP if wheat), then the Kisan Call Centre. No lecture, no blame, no bare price list.

asks_distress(message) -> True / False (word lists below; a "how much loss" cost question is not distress).
The answer itself is farmer_answers.distress.
"""

import re

# Clear signs of distress, on their own.
STRONG = ["ghata ho", "ghaata ho", "ghata hua", "ghaata hua", "ghate mein", "ghaate mein", "ghate me", "ghaate me",
          "pareshan", "pareshaan", "preshan", "pareshani", "dukhi", "barbad", "barbaad", "tension", "in loss",
          "loss ho gaya", "loss ho gya", "loss hua", "nuksan ho gaya", "nuksan ho gya", "nuksaan ho gaya",
          "nuksan hua", "rate nahi mil", "rate nahin mil", "bhav nahi mil", "bhaav nahi mil", "daam nahi mil",
          "dam nahi mil", "sahi rate nahi", "sahi bhav nahi", "mull nahi", "kuch nahi bacha", "kya karun", "kya karu",
          "घाटा हो", "घाटा हुआ", "घाटे में", "नुकसान हो गया", "नुकसान हुआ", "परेशान", "दुखी", "बर्बाद", "टेंशन",
          "भाव नहीं मिल", "दाम नहीं मिल", "रेट नहीं मिल", "क्या करूं", "क्या करूँ",
          "ਘਾਟਾ ਹੋ", "ਘਾਟੇ ਵਿੱਚ", "ਨੁਕਸਾਨ ਹੋ ਗਿਆ", "ਪਰੇਸ਼ਾਨ", "ਪ੍ਰੇਸ਼ਾਨ", "ਦੁਖੀ", "ਬਰਬਾਦ", "ਟੈਨਸ਼ਨ",
          "ਮੁੱਲ ਨਹੀਂ ਮਿਲ", "ਭਾਅ ਨਹੀਂ ਮਿਲ", "ਰੇਟ ਨਹੀਂ ਮਿਲ", "ਕੀ ਕਰਾਂ"]
# Weaker words: distress only with a "is / has become" and without a "how much" question.
WEAK = ["nuksan", "nuksaan", "nukasan", "nukshan", "loss", "ghata", "ghaata", "bahut kam", "bohot kam", "bahot kam",
        "नुकसान", "नुक़सान", "घाटा", "बहुत कम", "ਨੁਕਸਾਨ", "ਘਾਟਾ", "ਬਹੁਤ ਘੱਟ"]
STATE = ["hai", "he", "ho gaya", "ho gya", "hua", "ho raha", "ho rha", "है", "हो गया", "हुआ", "हो रहा",
         "ਹੈ", "ਹੋ ਗਿਆ", "ਹੋਇਆ", "ਹੋ ਰਿਹਾ"]
HOW_MUCH = ["kitna", "kitni", "kitne", "how much", "hoga", "hogi", "कितना", "कितनी", "कितने", "होगा", "होगी",
            "ਕਿੰਨਾ", "ਕਿੰਨੀ", "ਕਿੰਨੇ", "ਹੋਵੇਗਾ", "ਹੋਊ"]
# "kya karun" only counts as distress next to a price / loss word ("kya karun" alone is a general question).
_NEEDS_CONTEXT = {"kya karun", "kya karu", "क्या करूं", "क्या करूँ", "ਕੀ ਕਰਾਂ"}
_PRICE_WORDS = ["rate", "bhav", "bhaav", "daam", "price", "kam", "ghat", "loss", "nuksan", "भाव", "दाम", "रेट", "कम",
                "ਭਾਅ", "ਰੇਟ", "ਘੱਟ", "ਮੁੱਲ"]


def _has(text: str, word: str) -> bool:
    if word.isascii():
        return re.search(r"(?<![a-z])" + re.escape(word) + r"(?![a-z])", text) is not None
    return word in text


def asks_distress(message: str) -> bool:
    from chat_scope import normalize_text
    low = normalize_text(message)
    for w in STRONG:
        if _has(low, w) or (w.isascii() and re.search(r"(?<![a-z])" + re.escape(w), low)):
            if w in _NEEDS_CONTEXT and not any(_has(low, p) for p in _PRICE_WORDS if p != w):
                continue
            return True
    if any(_has(low, w) for w in WEAK) and any(_has(low, s) for s in STATE) and not any(_has(low, h) for h in HOW_MUCH):
        return True
    return False
