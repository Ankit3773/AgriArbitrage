"""
intent_router.py
================
Understands a farmer's message before anything answers it (2026-12-03, "Part 2").

understand(message, history, lang, pending) returns a frame:

  intent    one of INTENTS (price_today, mandi_overview, compare, trend, where_to_sell, earnings,
            sell_or_wait, cost, storage, msp, mandi_info, smalltalk, out_of_scope, unclear)
  sub       finer kind (cost: freight/fee/loading/spoilage/vehicle/route/distance; msp: rate/procurement/where;
            mandi_info: nearest/list/timing/phone; smalltalk: greeting/thanks/help/ack/repeat/confused/
            lang_switch; out_of_scope: disease/seed/fertilizer/loan/insurance/weather/politics/joke/scheme;
            sell_or_wait: weather/storage)
  crop, quantity_qtl, origin (farmer's Punjab mandi), target (sell mandi), place (mandi a price / overview
  question is about), mandis (named in this message), time (today/tomorrow/last_week/last_year/week)
  followup  True when the message only changed some details of the previous question
            ("aur?", "kal?", "Delhi mein?", "ਤੇ ਆਲੂ?", "और 10 क्विंटल हो तो?")
  src       where each slot came from: "message" | "context"
  ask       the ONE missing detail this intent truly needs ("crop" | "quantity" | "origin"), or None

Missing details are taken from the conversation first (the user turns are replayed oldest to newest),
and only then asked. The farmer's mandi is asked at most once per conversation; after that Amritsar is
assumed and said. Quantities understand digits and number words in Hinglish, Hindi and Punjabi with
kg / kilo / quintal / tonne units. Pure rules, no LLM, no numbers of its own.
"""

import re

from chat_scope import (
    SUPPORTED_BUY_MANDIS, SUPPORTED_CROPS, SUPPORTED_SELL_MANDIS,
    canonical_crop, canonical_mandi, find_crops, find_mandis, normalize_text,
)

INTENTS = ("price_today", "mandi_overview", "compare", "trend", "where_to_sell", "earnings", "sell_or_wait",
           "cost", "storage", "msp", "mandi_info", "offer_check", "distress", "multi_crop", "season", "money_target",
           "truck_share", "paperwork", "trust", "smalltalk", "out_of_scope", "unclear")
# Intents that answer a question with data: a later bare "Delhi?" / "aur?" / "kal?" continues them.
CONTENT = ("price_today", "mandi_overview", "compare", "trend", "where_to_sell", "earnings", "sell_or_wait",
           "cost", "storage", "msp", "mandi_info", "offer_check", "multi_crop", "season", "money_target", "truck_share")
# Intents that keep the conversation's details for the next turn without using them in this answer.
NON_CONTENT = ("smalltalk", "out_of_scope", "unclear", "distress", "paperwork", "trust")
QTY_INTENTS = ("where_to_sell", "earnings", "sell_or_wait", "cost", "storage")
MAX_QTY = 100000

# ── Quantity ─────────────────────────────────────────────────────────────────
NUMBER_WORDS = {
    # Hinglish (only read when a unit follows, so "do" / "das" in other senses are safe)
    "aadha": 0.5, "adha": 0.5, "half": 0.5, "dedh": 1.5, "dhai": 2.5, "dhaai": 2.5, "ek": 1, "one": 1,
    "do": 2, "two": 2, "teen": 3, "three": 3, "char": 4, "chaar": 4, "four": 4, "panch": 5, "paanch": 5,
    "five": 5, "chhe": 6, "chhah": 6, "six": 6, "saat": 7, "seven": 7, "aath": 8, "eight": 8, "nau": 9,
    "nine": 9, "das": 10, "dus": 10, "ten": 10, "barah": 12, "baara": 12, "twelve": 12, "pandrah": 15,
    "fifteen": 15, "bees": 20, "bis": 20, "twenty": 20, "pachees": 25, "pachchis": 25, "pachis": 25,
    "tees": 30, "thirty": 30, "chalis": 40, "chaalis": 40, "chaalees": 40, "forty": 40, "pachas": 50,
    "pachaas": 50, "panjah": 50, "fifty": 50, "sattar": 70, "assi": 80, "sau": 100, "hundred": 100,
    # Hindi
    "आधा": 0.5, "डेढ़": 1.5, "डेढ": 1.5, "ढाई": 2.5, "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5,
    "पाँच": 5, "छह": 6, "छः": 6, "सात": 7, "आठ": 8, "नौ": 9, "दस": 10, "बारह": 12, "पंद्रह": 15,
    "बीस": 20, "पच्चीस": 25, "तीस": 30, "चालीस": 40, "पचास": 50, "साठ": 60, "सत्तर": 70, "अस्सी": 80,
    "सौ": 100,
    # Punjabi
    "ਅੱਧਾ": 0.5, "ਡੇਢ": 1.5, "ਢਾਈ": 2.5, "ਇੱਕ": 1, "ਇਕ": 1, "ਦੋ": 2, "ਤਿੰਨ": 3, "ਚਾਰ": 4, "ਪੰਜ": 5,
    "ਛੇ": 6, "ਸੱਤ": 7, "ਅੱਠ": 8, "ਨੌਂ": 9, "ਦਸ": 10, "ਦੱਸ": 10, "ਬਾਰਾਂ": 12, "ਪੰਦਰਾਂ": 15, "ਵੀਹ": 20,
    "ਪੱਚੀ": 25, "ਤੀਹ": 30, "ਚਾਲੀ": 40, "ਪੰਜਾਹ": 50, "ਸੱਠ": 60, "ਸੌ": 100,
}
_UNIT = (r"(quintals?|qtls?|qtl|kwintal|kuintal|quintal|quintel|q|क्विंटल|कुंतल|क्वि|ਕੁਇੰਟਲ|ਕੁਇੰ"
         r"|tonnes?|tons?|टन|ਟਨ|kgs?|kilos?|kilograms?|kilo|किलोग्राम|किलो|ਕਿਲੋਗ੍ਰਾਮ|ਕਿੱਲੋ|ਕਿਲੋ)"
         r"(?![a-z]|मी|ਮੀ)")  # not "किलोमीटर" / "ਕਿਲੋਮੀਟਰ" (km)
_QTY_RE = re.compile(r"(\d+(?:\.\d+)?)\s*" + _UNIT)
# Counted units whose size differs by place: never converted without asking "1 man / bori = kitne kilo?"
COUNT_UNITS = {
    "man": ["maunds", "maund", "mann", "man", "मन", "ਮਣ", "ਮੰਨ"],
    "bori": ["boriyan", "boriya", "bori", "bora", "bore", "bags", "bag", "katte", "katta", "thaile", "thaila",
             "sacks", "sack", "बोरियां", "बोरियाँ", "बोरी", "बोरा", "बोरे", "कट्टे", "कट्टा", "थैले", "थैला",
             "ਬੋਰੀਆਂ", "ਬੋਰੀ", "ਬੋਰਾ", "ਬੋਰੇ", "ਥੈਲੇ", "ਥੈਲਾ", "ਗੱਟੇ", "ਗੱਟਾ", "ਕੱਟੇ", "ਕੱਟਾ"],
}
_COUNT_WORDS = sorted({w for ws in COUNT_UNITS.values() for w in ws}, key=len, reverse=True)
_COUNT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(" + "|".join(re.escape(w) for w in _COUNT_WORDS) + r")"
                       r"(?![a-zऀ-ॿ਀-੿])")
_KG_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:kgs?|kilos?|kilograms?|किलोग्राम|किलो|ਕਿਲੋਗ੍ਰਾਮ|ਕਿੱਲੋ|ਕਿਲੋ)(?![a-z]|मी|ਮੀ)")
MAX_UNIT_KG = 200

# "dedh sau" = 150, "sava sau" = 125, "dhai sau" = 250, "saadhe teen sau" = 350, "paune do sau" = 175
_PREFIX = {"sava": 0.25, "savaa": 0.25, "sawa": 0.25, "सवा": 0.25, "ਸਵਾ": 0.25,
           "saadhe": 0.5, "sadhe": 0.5, "saade": 0.5, "sade": 0.5, "साढ़े": 0.5, "साढे": 0.5, "ਸਾਢੇ": 0.5,
           "paune": -0.25, "pone": -0.25, "पौने": -0.25, "ਪੌਣੇ": -0.25}
_SCALE = {"sau": 100, "सौ": 100, "ਸੌ": 100, "hazar": 1000, "hazaar": 1000, "hajar": 1000, "हज़ार": 1000,
          "हजार": 1000, "ਹਜ਼ਾਰ": 1000, "ਹਜਾਰ": 1000}


def _alt(words):
    return "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))


_FOLLOW = r"\s*(?:" + _UNIT + r"|(?:" + _alt(_COUNT_WORDS) + r")(?![a-zऀ-ॿ਀-੿]))"
_SPOKEN_RE = None


def _spoken_re():
    global _SPOKEN_RE
    if _SPOKEN_RE is None:
        b, e = r"(?<![\wऀ-ॿ਀-੿])", r"(?![a-zऀ-ॿ਀-੿])"
        num = r"(?:\d+(?:\.\d+)?|" + _alt([w for w in NUMBER_WORDS if NUMBER_WORDS[w] < 100]) + r")"
        _SPOKEN_RE = re.compile(
            b + r"(?:(?P<pre>" + _alt(_PREFIX) + r")\s+)?(?:(?P<num>" + num + r")" + e + r")?\s*"
            r"(?:(?P<scale>" + _alt(_SCALE) + r")" + e + r")?(?=(?P<unit>" + _FOLLOW + r")?)")
    return _SPOKEN_RE


def spoken_numbers(text: str) -> str:
    """Spoken amounts as digits, only before a hundred / thousand or a unit: 'dedh sau quintal' -> '150 quintal'."""
    def sub(m):
        pre, num, scale, unit = m.group("pre"), m.group("num"), m.group("scale"), m.group("unit")
        if not (num or pre) or not (scale or unit):
            return m.group(0)
        if num and not num[0].isdigit() and not scale and not pre:
            v = NUMBER_WORDS[num]            # "dhai quintal": plain number word before a unit
        else:
            base = float(num) if num and num[0].isdigit() else NUMBER_WORDS.get(num, None) if num else None
            if pre:
                if base is None and _PREFIX[pre] < 0.5:
                    v = 1 + _PREFIX[pre]     # "sava sau" = 1.25 x 100, "paune sau" = 0.75 x 100
                elif base is None:
                    return m.group(0)        # "saadhe sau" is not a number
                else:
                    v = base + _PREFIX[pre]
            else:
                v = base if base is not None else 1
        v *= _SCALE.get(scale, 1) if scale else 1
        txt = f"{v:g}"
        return txt + (" " if m.group(0).endswith(" ") or (unit and not unit.startswith(" ")) else "")
    return _spoken_re().sub(sub, text)


def parse_count(text: str):
    """'20 man' / '100 bori' / 'bees boriyan' -> {"count": 20, "unit": "man" | "bori", "kg": size if said}, else None."""
    low = spoken_numbers(normalize_text(text))
    m = _COUNT_RE.search(low)
    if not m:
        return None
    n = float(m.group(1))
    unit = next(k for k, ws in COUNT_UNITS.items() if m.group(2) in ws)
    kg = None
    for k in _KG_RE.finditer(low):  # "100 bori, 50 kilo wali" / "1 man = 40 kg": the size, not the quantity
        v = float(k.group(1))
        if 0 < v <= MAX_UNIT_KG:
            kg = v
            break
    if n == 1 and kg:
        later = _COUNT_RE.search(low, m.end())
        if later:                            # "1 man = 40 kg, 20 man hai"
            n = float(later.group(1))
    return {"count": n, "unit": unit, "kg": kg} if 0 < n <= MAX_QTY * 10 else None


def unit_size_answer(text: str):
    """Answer to "1 man = kitne kilo?": '⚖️ 40 kg', '40', 'chalis kilo' -> 40.0 (1..200 kg), else None."""
    low = spoken_numbers(normalize_text(text))
    m = _KG_RE.search(low)
    if m:
        v = float(m.group(1))
        return v if 0 < v <= MAX_UNIT_KG else None
    nums = _NUM_RE.findall(low) if "_NUM_RE" in globals() else re.findall(r"(?<![\w.])(\d+(?:\.\d+)?)", low)
    low2 = low.strip(" ?.!,")
    if low2 in NUMBER_WORDS:
        return float(NUMBER_WORDS[low2])
    if len(nums) == 1 and len(low) <= 20:
        v = float(nums[0])
        return v if 0 < v <= MAX_UNIT_KG else None
    return None
_WORD_QTY_RE = re.compile(
    r"(?<![\w])(" + "|".join(sorted((re.escape(w) for w in NUMBER_WORDS), key=len, reverse=True)) + r")\s+" + _UNIT)
_BARE_NUM_RE = re.compile(r"^\D{0,12}?(\d+(?:\.\d+)?)\D{0,20}$")
_NUM_RE = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?)")


def _to_qtl(n: float, unit: str):
    if unit.startswith(("ton", "टन", "ਟਨ")):
        n *= 10
    elif unit.startswith(("kg", "kilo", "किलो", "ਕਿਲੋ", "ਕਿੱਲੋ")):
        n = round(n / 100, 2)  # 1 quintal = 100 kg
    return n if 0 < n <= MAX_QTY else None


def parse_quantity(text: str):
    """Quantity in quintal from digits or number words with a unit ('das quintal', 'दो टन', '500 ਕਿੱਲੋ',
    'dedh sau quintal'), else None. Counted units (man / bori) are not quantities until their size is known."""
    low = spoken_numbers(normalize_text(text))
    if _COUNT_RE.search(low):
        return None
    m = _QTY_RE.search(low)
    if m:
        return _to_qtl(float(m.group(1)), m.group(2))
    m = _WORD_QTY_RE.search(low)
    if m:
        return _to_qtl(float(NUMBER_WORDS[m.group(1)]), m.group(2))
    return None


def bare_number(text: str):
    """'25', '25 hi', 'das', 'dedh sau' -> 25 / 10 / 150 (an answer to "how much?"), else None."""
    low = normalize_text(text).strip(" ?.!,")
    if any(w in low.split() for w in _SCALE):
        low = spoken_numbers(low + " quintal").replace(" quintal", "").strip()
    if low in NUMBER_WORDS:
        return float(NUMBER_WORDS[low])
    m = _BARE_NUM_RE.match(low)
    if m and len(_NUM_RE.findall(low)) == 1:
        v = float(m.group(1))
        return v if 0 < v <= MAX_QTY else None
    return None


def parse_prices(text: str) -> list:
    """Numbers that are not the quantity (e.g. buy / sell Rs per quintal)."""
    low = normalize_text(text)
    span = None
    m = _QTY_RE.search(low)
    if m:
        span = m.span(1)
    return [float(n.group(1)) for n in _NUM_RE.finditer(low) if not (span and n.span(1) == span)]


# ── Words ────────────────────────────────────────────────────────────────────
def _has(text: str, word: str) -> bool:
    """ASCII words match at a word start (so 'bech' finds 'bechun'); Indic words as substrings."""
    if word.isascii():
        return re.search(r"(?<![a-z])" + re.escape(word), text) is not None
    return word in text


def _word(text: str, word: str) -> bool:
    """Whole word (for short words like 'ya', 'or', 'ok')."""
    if word.isascii():
        return re.search(r"(?<![a-z])" + re.escape(word) + r"(?![a-z])", text) is not None
    return re.search(r"(?<![\w])" + re.escape(word) + r"(?![\w])", text) is not None


def _any(text, words) -> bool:
    return any(_has(text, w) for w in words)


TIME_WORDS = {
    "last_year": ["last year", "pichhle saal", "pichle saal", "pichhle sal", "pichla saal", "isi time",
                  "पिछले साल", "पिछला साल", "ਪਿਛਲੇ ਸਾਲ", "ਪਿਛਲਾ ਸਾਲ"],
    "last_week": ["last week", "pichhle hafte", "pichle hafte", "week ago", "hafte pehle", "पिछले हफ्ते",
                  "पिछले हफ़्ते", "पिछले सप्ताह", "ਪਿਛਲੇ ਹਫ਼ਤੇ", "ਪਿਛਲੇ ਹਫਤੇ"],
    "last_month": ["last month", "pichhle mahine", "pichle mahine", "mahine pehle", "month ago", "पिछले महीने",
                   "पिछला महीना", "ਪਿਛਲੇ ਮਹੀਨੇ", "ਪਿਛਲਾ ਮਹੀਨਾ"],
    "tomorrow": ["tomorrow", "kal", "कल", "ਕੱਲ੍ਹ", "ਕੱਲ", "ਭਲਕੇ"],
    "week": ["1 hafta", "ek hafta", "ek hafte", "1 week", "one week", "a week", "hafta", "एक हफ्ता", "हफ्ता",
             "हफ़्ता", "ਇੱਕ ਹਫ਼ਤਾ", "ਹਫ਼ਤਾ", "ਹਫਤਾ", "ik hafta"],
    "today": ["today", "aaj", "abhi", "now", "current", "live", "आज", "अभी", "ਅੱਜ", "ਅਜ", "ਹੁਣ", "ajj"],
    # "what will the price be?" = the model's estimate
    "future": ["will be", "going to be", "forecast", "rahega", "rahegi", "rahenge", "रहेगा", "रहेगी", "होगा",
               "होगी", "अनुमान", "ਰਹੇਗਾ", "ਰਹੇਗੀ", "ਹੋਵੇਗਾ", "ਹੋਵੇਗੀ", "ਅੰਦਾਜ਼ਾ"],
}

LANG_SWITCH = {"pa": ["punjabi", "ਪੰਜਾਬੀ", "पंजाबी"], "hi": ["hindi", "हिंदी", "हिन्दी", "ਹਿੰਦੀ"],
               "en": ["english", "angrezi", "angreji", "अंग्रेज़ी", "अंग्रेजी", "ਅੰਗਰੇਜ਼ੀ"]}
_SWITCH_VERBS = ["bolo", "bol", "baat", "likho", "reply", "speak", "talk", "answer", "mein", "me", "main", "vich",
                 "बोलो", "बात", "लिखो", "में", "ਬੋਲੋ", "ਗੱਲ", "ਲਿਖੋ", "ਵਿੱਚ", "ਚ"]

OUT_OF_SCOPE = [
    ("disease", ["rog", "bimari", "beemari", "keeda", "keede", "kida", "dawai", "dawa", "spray", "jhulsa",
                 "blight", "pest", "disease", "fungus", "रोग", "बीमारी", "कीड़", "कीट", "दवाई", "दवा ", "छिड़काव",
                 "झुलसा", "ਰੋਗ", "ਬਿਮਾਰੀ", "ਕੀੜ", "ਦਵਾਈ", "ਸਪਰੇਅ", "ਝੁਲਸ"]),
    ("seed", ["seed", "beej", "variety", "kism", "बीज", "किस्म", "ਬੀਜ", "ਕਿਸਮ"]),
    ("fertilizer", ["khad", "urea", "dap", "fertili", "खाद", "यूरिया", "ਖਾਦ", "ਯੂਰੀਆ"]),
    ("loan", ["loan", "karza", "karz", "kcc", "credit card", "interest", "byaj", "लोन", "कर्ज", "क़र्ज़",
              "क्रेडिट कार्ड", "ब्याज", "ਲੋਨ", "ਕਰਜ਼", "ਕਰਜ", "ਕ੍ਰੈਡਿਟ ਕਾਰਡ", "ਵਿਆਜ"]),
    ("insurance", ["insurance", "bima", "beema", "pmfby", "बीमा", "ਬੀਮਾ"]),
    ("weather", ["baarish", "barish", "barsaat", "rain", "weather", "mausam", "buai", "buvai", "bijai",
                 "sowing", "sow ", "बारिश", "मौसम", "बुवाई", "बुआई", "ਮੀਂਹ", "ਮੌਸਮ", "ਬਿਜਾਈ", "ਬਾਰਿਸ਼"]),
    ("politics", ["election", "chunav", "vote", "neta", "sarkar kaun", "modi", "चुनाव", "वोट", "नेता",
                  "ਚੋਣ", "ਵੋਟ", "ਨੇਤਾ"]),
    ("joke", ["joke", "chutkula", "funny", "चुटकुला", "मज़ाक", "ਚੁਟਕਲਾ", "ਮਜ਼ਾਕ"]),
    ("scheme", ["yojana", "scheme", "subsidy", "pm kisan", "pm-kisan", "योजना", "सब्सिडी", "ਯੋਜਨਾ", "ਸਬਸਿਡੀ"]),
]

PROCURE_WORDS = ["sarkari khareed", "sarkari kharid", "sarkari khrid", "procurement", "govt purchase",
                 "government purchase", "government buy", "govt buy", "sarkar kab", "sarkar kharid",
                 "kharidegi sarkar", "kharidegi", "khareedegi", "खरीदेगी", "ख़रीदेगी", "ਖਰੀਦੇਗੀ", "ਖ਼ਰੀਦੇਗੀ", "sarkar khareed", "सरकार कब", "सरकार खरीद", "ਸਰਕਾਰ ਕਦੋਂ", "ਸਰਕਾਰ ਖਰੀਦ",
                 "सरकारी खरीद", "सरकारी ख़रीद", "ਸਰਕਾਰੀ ਖਰੀਦ", "ਸਰਕਾਰੀ ਖ਼ਰੀਦ"]
WHERE_WORDS = ["where", "kahan", "kahaan", "kidhar", "kithe", "कहाँ", "कहां", "किधर", "ਕਿੱਥੇ", "ਕਿਥੇ"]

MANDI_TIMING = ["kab khul", "khulti", "khulegi", "khulta", "opening time", "open", "timing", "band hoti",
                "band hogi", "kab band", "खुलती", "खुलेगी", "खुलता", "बंद", "ਖੁੱਲ੍ਹ", "ਖੁਲ੍ਹ", "ਖੁੱਲ", "ਬੰਦ"] + [
                "chhutti", "chutti", "holiday", "holidays", "closed", "छुट्टी", "अवकाश", "ਛੁੱਟੀ"]
MANDI_PHONE = ["phone", "number", "contact", "mobile", "helpline", "फोन", "फ़ोन", "नंबर", "संपर्क", "ਫ਼ੋਨ",
               "ਫੋਨ", "ਨੰਬਰ", "ਸੰਪਰਕ"]
CROP_GENERIC = ["fasal", "fasl", "fasle", "crop", "crops", "sabzi", "sabji", "फसल", "फ़सल", "सब्जी", "सब्ज़ी",
                "ਫ਼ਸਲ", "ਫਸਲ", "ਸਬਜ਼ੀ", "ਸਬਜੀ"]
MANDI_LIST = ["kaun kaun", "kon kon", "which mandis", "mandis in", "markets in", "list of mandi", "kitni mandi",
              "कौन कौन", "कौन-कौन", "मंडियां", "मंडियाँ", "ਕਿਹੜੀਆਂ", "ਮੰਡੀਆਂ"]

# "kaun si mandiyan hai" (a list only when no crop and no price word is named)
MANDI_LIST_SOFT = ["kaun si mandi", "kaunsi mandi", "konsi mandi", "kon si mandi", "kaun si mandiyan", "mandiyan",
                   "which markets", "how many mandis", "कौन सी मंडी", "कौनसी मंडी", "कितनी मंडी", "ਕਿਹੜੀ ਮੰਡੀ",
                   "ਕਿੰਨੀਆਂ ਮੰਡੀਆਂ"]
DISTRICT_WORDS = ["district", "zila", "zile", "jila", "jile", "ज़िले", "जिले", "ज़िला", "जिला", "ਜ਼ਿਲ੍ਹੇ", "ਜ਼ਿਲ੍ਹਾ",
                  "ਜਿਲ੍ਹੇ", "ਜਿਲ੍ਹਾ"]
# "compare / aas paas ki mandiyon mein bhav": one crop across the nearby mandis
COMPARE_STRONG = ["compare", "comparison", "tulna", "mukabla", "muqabla", "तुलना", "मुकाबला", "ਤੁਲਨਾ", "ਮੁਕਾਬਲਾ"]
MANDIS_PLURAL = ["mandiyon", "mandiyo", "mandis", "markets", "mandiyan", "मंडियों", "मंडियाँ", "मंडियां", "ਮੰਡੀਆਂ",
                 "ਮੰਡੀਆਂ ਵਿੱਚ", "sab mandi", "all mandi", "har mandi", "सब मंडी", "ਸਾਰੀਆਂ ਮੰਡੀਆਂ"]

ALL_MANDIS_WORDS = ["sab mandi", "sabhi mandi", "all mandi", "har mandi", "every mandi", "all markets",
                    "सब मंडि", "सभी मंडि", "हर मंडी", "ਸਾਰੀਆਂ ਮੰਡੀਆਂ", "ਸਭ ਮੰਡੀਆਂ", "ਹਰ ਮੰਡੀ"]

COST_KINDS = [
    ("loading", ["loading", "unloading", "palledari", "palledaari", "hammali", "लोडिंग", "पल्लेदारी", "हम्माली",
                 "ਲੋਡਿੰਗ", "ਪੱਲੇਦਾਰੀ"]),
    ("commission", ["commission", "aadhat", "aadhti", "arhat", "aarhat", "arhtiya", "arhatiya", "aarhti", "arhti",
                    "dalali", "dalaali", "कमीशन", "आढ़त", "आढ़ती", "आढ़तिया", "दलाली", "ਕਮਿਸ਼ਨ", "ਆੜ੍ਹਤ", "ਦਲਾਲੀ"]),
    ("fee", ["fee", "fees", "fis", "फीस", "फ़ीस", "ਫੀਸ", "ਫ਼ੀਸ"]),
    ("vehicle", ["gaadi", "gadi", "truck", "vehicle", "tempo", "trolley", "tractor", "गाड़ी", "गाडी", "ट्रक",
                 "टेम्पो", "ट्रॉली", "ਗੱਡੀ", "ਟਰੱਕ", "ਟਰਾਲੀ", "ਟੈਂਪੂ"]),
    ("spoilage", ["kharab", "kharaab", "spoil", "damage", "sad ja", "galna", "nuksan raste", "खराब", "ख़राब",
                  "सड़", "ਖ਼ਰਾਬ", "ਖਰਾਬ"]),
    ("freight", ["bhada", "bhaada", "bhara", "kiraya", "kiraaya", "freight", "transport", "dhulai", "dhuai",
                 "भाड़ा", "भाडा", "किराया", "ढुलाई", "ਭਾੜਾ", "ਕਿਰਾਇਆ", "ਢੁਆਈ"]),
    ("route", ["kharcha", "kharch", "cost", "expense", "खर्च", "ਖਰਚ", "ਖ਼ਰਚ"]),
]
COSTLY_GUARD = ["costly", "costliest"]
# "Amritsar se Delhi kitni door hai?", "how far is Jaipur": road distance (cost sub "distance")
DISTANCE_WORDS = ["distance", "how far", "how many km", "how many kilomet", "kitni door", "kitni dur", "kitna door",
                  "kitna dur", "kinni door", "kinni dur", "kitne km", "kitne kilomet", "kinne km", "kinne kilomet",
                  "doori", "कितनी दूर", "कितना दूर", "दूरी", "कितने किलोमीटर", "कितने km", "कितने कि.मी",
                  "ਕਿੰਨੀ ਦੂਰ", "ਕਿੰਨਾ ਦੂਰ", "ਦੂਰੀ", "ਕਿੰਨੇ ਕਿਲੋਮੀਟਰ", "ਕਿੰਨੇ km"]

STORAGE_WORDS = ["cold storage", "cold store", "storage", "store", "rakh", "hold", "godown", "कोल्ड",
                 "स्टोर", "रख", "गोदाम", "ਕੋਲਡ", "ਸਟੋਰ", "ਰੱਖ", "ਗੁਦਾਮ"]
HOW_LONG = ["kitne din", "kitna time", "how many days", "how long", "कितने दिन", "कितना समय", "ਕਿੰਨੇ ਦਿਨ",
            "ਕਿੰਨਾ ਸਮਾਂ"]
WAIT_WORDS = ["ruk", "wait", "intezar", "intzar", "baad mein", "baad me", "later", "abhi bech", "abhi bechu",
              "kab bech", "when to sell", "when should i sell", "best time", "aadha", "half", "rok", "should i wait",
              "रुक", "इंतज़ार", "इंतजार", "बाद में", "अभी बेच", "कब बेच", "ਰੁਕ", "ਉਡੀਕ", "ਬਾਅਦ", "ਹੁਣੇ ਵੇਚ",
              "ਹੁਣ ਵੇਚ", "ਕਦੋਂ ਵੇਚ", "ਰੋਕ"]
WHEN_WORDS = ["kab", "when", "कब", "ਕਦੋਂ"]
SELL_WORDS = ["sell", "bech", "vech", "bik", "बेच", "बिक", "ਵੇਚ", "ਵਿਕ"]

COMPARE_WORDS = ["ya", "or", "vs", "versus", "compare", "farak", "fark", "difference", "zyada", "jyada", "behtar",
                 "या", "तुलना", "फर्क", "फ़र्क", "ज़्यादा", "ज्यादा", "ਜਾਂ", "ਤੁਲਨਾ", "ਫ਼ਰਕ", "ਫਰਕ", "ਵੱਧ"]
TREND_WORDS = ["badh raha", "badh rha", "badh rahi", "gir raha", "gir rha", "gir rahi", "ghat raha", "trend",
               "going up", "going down", "up or down", "badla", "change", "rising", "falling", "ago", "vs today",
               "बढ़ रहा", "बढ़ रही", "गिर रहा", "गिर रही", "घट रहा", "बदला", "बदलाव", "ਵੱਧ ਰਿਹਾ", "ਵਧ ਰਿਹਾ",
               "ਘੱਟ ਰਿਹਾ", "ਘਟ ਰਿਹਾ", "ਬਦਲਿਆ", "ਬਦਲਾਅ"]
EARN_WORDS = ["kitne paise", "kitna paisa", "kitne pese", "kitna milega", "kitne milenge", "kitna milenga",
              "milega", "milenge", "kamai", "kamaai", "kamaunga", "kamaoonga", "kamaenge", "kamayenge",
              "कमाऊंगा", "कमाऊँगा", "कमाएंगे", "ਕਮਾਵਾਂਗਾ", "ਕਮਾਂਵਾਂਗਾ", "how much money", "how much will i get", "how much will i earn",
              "earn", "profit", "munafa", "munaafa", "fayda", "faida", "fayeda", "labh", "income",
              "कितने पैसे", "कितना पैसा", "कितना मिलेगा", "मिलेगा", "मिलेंगे", "मुनाफा", "मुनाफ़ा", "फायदा",
              "फ़ायदा", "लाभ", "कमाई", "ਕਿੰਨੇ ਪੈਸੇ", "ਕਿੰਨਾ ਮਿਲੇਗਾ", "ਮਿਲੇਗਾ", "ਮਿਲਣਗੇ", "ਮੁਨਾਫ਼ਾ", "ਮੁਨਾਫਾ",
              "ਫ਼ਾਇਦਾ", "ਫਾਇਦਾ", "ਕਮਾਈ", "ਪੈਸੇ", "kinne paise"]
WHERE_SELL_WORDS = ["where", "sell", "kahan", "kahaan", "kidhar", "kithe", "bech", "vech", "best mandi", "le jaun",
                    "le jaaun", "le jau", "le jaye", "le ja", "कहाँ", "कहां", "किधर", "बेच", "ले जाऊं",
                    "ले जाऊँ", "ले जाएं", "ਕਿੱਥੇ", "ਕਿਥੇ", "ਵੇਚ", "ਲੈ ਜਾਵਾਂ", "ਲੈ ਜਾਈਏ"]
PRICE_WORDS = ["rate", "bhav", "bhaav", "bhaw", "bhao", "daam", "dam", "price", "kimat", "keemat", "mandi rate",
               "भाव", "दाम", "रेट", "कीमत", "क़ीमत", "ਭਾਅ", "ਰੇਟ", "ਕੀਮਤ", "ਮੁੱਲ"]
ACCURACY_WORDS = ["accurate", "accuracy", "reliable", "how good", "rmse", "model", "सटीक", "भरोसा", "ਸਹੀ ਹੈ",
                  "ਭਰੋਸਾ"]

SMALLTALK = [
    ("confused", ["samajh nahi", "samjh nahi", "samajh nhi", "samjha nahi", "didn't understand", "did not understand",
                  "not clear", "confus", "kya matlab", "समझ नहीं", "समझा नहीं", "ਸਮਝ ਨਹੀਂ", "ਸਮਝ ਨੀ"]),
    ("repeat", ["dobara", "dubara", "phir se", "fir se", "again", "repeat", "once more", "दोबारा", "फिर से",
                "ਦੁਬਾਰਾ", "ਫਿਰ ਤੋਂ", "ਮੁੜ ਦੱਸ"]),
]
ACK_WORDS = ["ok", "okay", "okk", "theek", "thik", "accha", "achha", "acha", "hmm", "haan", "han", "ji", "sahi",
             "ठीक", "अच्छा", "हाँ", "हां", "जी", "ਠੀਕ", "ਅੱਛਾ", "ਹਾਂ", "ਜੀ", "ਚੰਗਾ", "ਵਧੀਆ"]
MORE_WORDS = ["aur", "or", "and", "more", "aur batao", "aur bataiye", "tell me more", "next", "phir", "fir",
              "और", "और बताओ", "फिर", "ਹੋਰ", "ਹੋਰ ਦੱਸੋ", "ਤੇ", "ਫਿਰ"]
# "aur?" after an answer: the natural next question for that intent
MORE_NEXT = {"price_today": "trend", "trend": "sell_or_wait", "mandi_overview": "compare", "compare": "trend",
             "where_to_sell": "sell_or_wait", "earnings": "sell_or_wait", "sell_or_wait": "cost",
             "cost": "where_to_sell", "storage": "sell_or_wait", "msp": "msp", "mandi_info": "where_to_sell"}


def _clean(text: str) -> str:
    return re.sub(r"[?!.,।॥]+", " ", normalize_text(text)).strip()


def extract(message: str) -> dict:
    """Entities named in one message (no context)."""
    low = normalize_text(message)
    crops = find_crops(message)
    mandis = find_mandis(message)
    time = next((k for k, ws in TIME_WORDS.items() if _any(low, ws)), None)
    if time == "tomorrow" and _any(low, ["kal baarish", "kal barish", "कल बारिश", "ਕੱਲ੍ਹ ਮੀਂਹ"]):
        time = None
    return {
        "crops": crops,
        "crop": crops[0] if crops else None,
        "mandis": mandis,
        "origin": next((m for m in mandis if m in SUPPORTED_BUY_MANDIS), None),
        "target": next((m for m in mandis if m in SUPPORTED_SELL_MANDIS), None),
        "place": mandis[0] if mandis else None,
        "quantity_qtl": parse_quantity(message),
        "count": parse_count(message),
        "prices": parse_prices(message),
        "time": time,
    }


def lang_switch(message: str):
    """'Punjabi mein bolo' -> 'pa' (short messages only), else None."""
    low = _clean(message)
    if len(low.split()) > 6:
        return None
    for lg, names in LANG_SWITCH.items():
        if _any(low, names) and _any(low, _SWITCH_VERBS):
            return lg
    return None


def _says_mandi(low: str, e: dict) -> bool:
    return "mandi" in low or "मंडी" in low or "ਮੰਡੀ" in low or "market" in low or bool(e["mandis"])


def classify(message: str, e: dict | None = None):
    """(intent, sub) from keywords in one message, or (None, None) when it has no question words."""
    import general_chat
    import mandi_overview
    import nearest_mandi
    e = e or extract(message)
    low = normalize_text(message).replace("’", "'")
    sells = _any(low, SELL_WORDS)

    if lang_switch(message):
        return "smalltalk", "lang_switch"
    import farmer_care
    import help_desk
    import offer_check
    import truck_share
    paper = help_desk.asks_paperwork(message)
    if paper:
        return "paperwork", paper   # payment / J-form / eNAM: honest line + who to ask, never a made-up rule
    if offer_check.asks_offer(message):
        # "vyapari 1800 de raha hai", "ਆੜ੍ਹਤੀ 1500 ਦੇ ਰਿਹਾ": an offer, not an arhtiya-commission question
        return "offer_check", None
    if farmer_care.asks_distress(message):
        return "distress", None   # one calm line + practical options + Kisan Call Centre (farmer_answers.distress)
    trust = help_desk.asks_trust(message)
    if trust:
        return "trust", trust     # where prices come from / how right the estimates are / 7-day limit / not guaranteed
    if truck_share.asks_share(message):
        return "truck_share", None  # combine the loads: vehicle tier for the total, freight per farmer alone vs shared
    if _any(low, DISTANCE_WORDS) and not sells and not _any(low, PRICE_WORDS):
        return "cost", "distance"   # road km between two mandis (config.py / OSRM cache), never a price overview
    for sub, words in OUT_OF_SCOPE:
        if _any(low, words):
            if sub == "weather" and e["crop"] and (sells or _any(low, WAIT_WORDS)):
                return "sell_or_wait", "weather"  # "baarish aane wali hai, abhi bech doon tamatar?"
            return "out_of_scope", sub
    if general_chat.asks_msp(message) or _any(low, PROCURE_WORDS):
        if _any(low, PROCURE_WORDS) or (_any(low, WHEN_WORDS) and not _any(low, WHERE_WORDS)):
            return "msp", "procurement"
        return "msp", ("where" if _any(low, WHERE_WORDS) or sells else "rate")
    import money_target
    import multi_crop
    import seasonality
    if money_target.parse_money_target(message):
        return "money_target", None        # "mujhe 2 lakh chahiye": quintals needed at the best net price
    season = seasonality.asks_season(message)
    if season:
        return "season", season            # "kis mahine" = best / worst month; "April tak rukun?" = hold
    if multi_crop.asks_several(message, e["crops"]):
        return "multi_crop", None          # every crop named, each with its quantity
    if _any(low, ACCURACY_WORDS) and not e["crop"]:
        return "unclear", "accuracy"
    if (_any(low, COMPARE_STRONG) or (_any(low, PRICE_WORDS) and _any(low, MANDIS_PLURAL))) and len(e["mandis"]) < 2 \
            and not sells and not _any(low, WHERE_WORDS):
        # "aas paas ki mandiyon mein aloo ka bhav", "compare onion prices", "sab mandiyon mein aloo"
        return "compare", ("all" if _any(low, ALL_MANDIS_WORDS) else "nearby")
    if nearest_mandi.asks_nearby(message):
        return "mandi_info", "nearest"
    if _any(low, MANDI_PHONE) and _says_mandi(low, e):
        return "mandi_info", "phone"
    if _any(low, MANDI_TIMING) and _says_mandi(low, {"mandis": []}):
        return "mandi_info", "timing"
    if _any(low, MANDI_LIST) and _says_mandi(low, {"mandis": []}) and not _any(low, CROP_GENERIC):
        return "mandi_info", "list"
    if (_any(low, MANDI_LIST_SOFT) or (_any(low, DISTRICT_WORDS) and _says_mandi(low, {"mandis": []}))) \
            and not e["crop"] and not _any(low, PRICE_WORDS) and not _any(low, CROP_GENERIC):
        return "mandi_info", "list"
    if mandi_overview.asks_costly(message):
        return ("price_today", None) if e["crop"] else ("mandi_overview", "costly")
    if not e["crop"] and not _any(low, WHERE_WORDS) and mandi_overview.asks_overview(message):
        return "mandi_overview", None     # "what is selling in Delhi mandi today?" = all crops there
    waits = _any(low, WAIT_WORDS)
    if not _any(low, COSTLY_GUARD):
        for sub, words in COST_KINDS:
            if sub == "spoilage" and waits:
                continue  # "kal tak rukun to kharab to nahi hoga?" = sell today or wait
            if _any(low, words):
                if sub == "route" and _any(low, STORAGE_WORDS):
                    break     # "storage da kharcha?" = what holding costs, not freight
                return "cost", sub
    storage = _any(low, STORAGE_WORDS)
    if storage and (_any(low, HOW_LONG) or not (sells or _any(low, WAIT_WORDS))):
        return "storage", None
    if storage:
        return "sell_or_wait", "storage"
    if _any(low, WAIT_WORDS) or (_any(low, WHEN_WORDS) and sells) or (e["time"] == "week" and sells):
        return "sell_or_wait", None
    if len(e["mandis"]) >= 2 and any(_word(low, w) for w in COMPARE_WORDS):
        return "compare", None
    if _any(low, TREND_WORDS) or e["time"] in ("last_week", "last_month", "last_year"):
        return "trend", None
    if _any(low, EARN_WORDS):
        return "earnings", None
    if _any(low, WHERE_SELL_WORDS) or (_any(low, WHEN_WORDS) and e["crop"]):
        if _any(low, WHEN_WORDS) and not _any(low, WHERE_WORDS):
            return "sell_or_wait", None
        return "where_to_sell", None
    if _any(low, PRICE_WORDS):
        return ("price_today", None) if e["crop"] else ("mandi_overview", None)
    if not e["crop"] and mandi_overview.asks_overview(message):
        return "mandi_overview", None
    return None, None


def smalltalk_kind(message: str):
    import general_chat
    low = _clean(message)
    for sub, words in SMALLTALK:
        if _any(low, words):
            return sub
    kind = general_chat.kind_of(message)
    if kind:
        return {"help_me": "help"}.get(kind, kind)
    words = low.split()
    if words and len(words) <= 4 and all(any(_word(w, a) for a in ACK_WORDS) or w in ("hai", "है", "ਹੈ")
                                         for w in words):
        return "ack"
    return None


def is_more(message: str) -> bool:
    low = _clean(message)
    return bool(low) and low in MORE_WORDS


# ── Frames ───────────────────────────────────────────────────────────────────
def _empty() -> dict:
    return {"intent": None, "sub": None, "crop": None, "quantity_qtl": None, "origin": None, "target": None,
            "place": None, "time": None, "mandis": [], "prices": [], "followup": False, "src": {},
            "lang_switch": None, "matched": False, "ask": None, "asked_origin": False, "new_info": False,
            "amount": None, "crop_qty": [], "month": None, "count": None, "unit": None, "unit_kg": None,
            "unit_conv": False, "shares": [], "farmers": None, "split": None}


def _step(prev: dict, message: str, pending_ask: str | None = None) -> dict:
    """Frame for one message, given the frame of the conversation so far."""
    e = extract(message)
    if (pending_ask == "unit_size" or prev.get("ask") == "unit_size") and prev.get("count"):
        kg = unit_size_answer(message)      # "⚖️ 40 kg" answers "1 man = kitne kilo?"; it is not 0.4 quintal
        if kg:
            e["count"] = {"count": prev["count"], "unit": prev["unit"], "kg": kg}
            e["quantity_qtl"] = None
    intent, sub = classify(message, e)
    f = _empty()
    cnt = e.get("count")
    if cnt:
        f["count"], f["unit"] = cnt["count"], cnt["unit"]
        f["unit_kg"] = cnt["kg"] or (prev.get("unit_kg") if prev.get("unit") == cnt["unit"] else None)
        if f["unit_kg"]:
            e["quantity_qtl"] = round(cnt["count"] * f["unit_kg"] / 100, 2)
            f["unit_conv"] = True
        if intent is None and e["crop"]:
            intent = "where_to_sell"          # "20 man aloo" = I have this much to sell
    f["mandis"], f["prices"] = e["mandis"], e["prices"]
    f["matched"] = intent is not None
    if intent == "storage" and prev.get("intent") == "season" and prev.get("sub") == "hold" and prev.get("month") \
            and not (e["crop"] and e["crop"] != prev.get("crop")):
        intent, sub = "season", "hold"    # "storage da kharcha?" right after "April tak rukun?" = that hold's cost
    has_entity = bool(e["crop"] or e["mandis"] or e["quantity_qtl"] or e["time"])
    prev_content = prev.get("intent") in CONTENT

    if intent is None:
        if not has_entity and (pending_ask == "quantity" or (prev_content and prev.get("intent") in QTY_INTENTS)):
            qty_answer = bare_number(message)
            if qty_answer:
                e["quantity_qtl"] = qty_answer
                has_entity = True
        if not has_entity:
            kind = smalltalk_kind(message)
            if kind:
                intent, sub = "smalltalk", kind
            elif pending_ask and prev_content and not is_more(message):
                # "not sure" to an open question: ask the same ONE thing again
                intent, sub, f["followup"] = prev["intent"], prev.get("sub"), True
            elif is_more(message) and prev_content:
                intent, sub, f["followup"] = MORE_NEXT.get(prev["intent"], prev["intent"]), None, True
                if intent == "msp":
                    sub = "procurement" if prev.get("sub") != "procurement" else "where"
                elif intent == "cost":
                    sub = "route"
            else:
                intent = "unclear"
        elif prev_content:
            intent, sub, f["followup"] = prev["intent"], prev.get("sub"), True
            if intent == "mandi_overview" and e["crop"]:
                intent, sub = "price_today", None
            elif intent == "compare" and len(e["mandis"]) < 2 and (e["crop"] or e["mandis"]):
                intent, sub = "price_today", None
            elif intent == "mandi_info" and sub in ("list", "timing", "phone") and e["crop"]:
                intent, sub = "price_today", None
            elif intent == "where_to_sell" and e["target"] and not e["crop"]:
                intent = "earnings"
            elif intent == "msp" and e["crop"] and e["crop"] != "Wheat":
                sub = "rate"
            elif intent in ("price_today", "mandi_overview", "trend") and e["time"] == "tomorrow":
                intent = "price_today"
            elif intent in ("where_to_sell", "earnings") and e["time"] in ("tomorrow", "week"):
                intent = "sell_or_wait"
        else:
            if e["crop"] and e["quantity_qtl"]:
                intent = "where_to_sell"
            elif e["crop"]:
                intent = "price_today"
            elif e["mandis"]:
                intent = "mandi_overview"
            elif e["quantity_qtl"]:
                intent = "where_to_sell"
            else:
                intent = "unclear"
    elif intent == "smalltalk" and sub == "lang_switch":
        f["lang_switch"] = lang_switch(message)
    if intent == "where_to_sell" and e["target"]:
        intent = "earnings"  # "Delhi le jaun to?" = what do I get at Delhi

    f["intent"], f["sub"] = intent, sub
    src = {}

    def take(key, value, inherit=True):
        if value:
            f[key], src[key] = value, "message"
        elif inherit and prev.get(key):
            f[key], src[key] = prev[key], "context"

    keep = f["followup"] or intent in CONTENT
    take("crop", e["crop"], keep)
    take("quantity_qtl", e["quantity_qtl"], keep)
    take("origin", e["origin"], keep)
    # A sell mandi carries over into follow-ups ("Delhi mein?" -> "kal?") and cost questions, not new questions.
    take("target", e["target"], f["followup"] or (intent == "cost" and prev.get("intent") in CONTENT))
    take("place", e["place"], keep)
    if not f["prices"] and f["followup"] and intent in ("earnings", "offer_check") and prev.get("prices"):
        f["prices"] = prev["prices"]  # "I bought at 1800 ... sell at 2200" survives the origin question
    take("time", e["time"], f["followup"] and intent in ("price_today", "trend"))
    if e["mandis"] and e["place"] in SUPPORTED_BUY_MANDIS and not e["target"] and f["followup"]:
        f["target"] = None  # "Amritsar" after a price at Delhi: the new place
    if intent in QTY_INTENTS and e["place"] in SUPPORTED_BUY_MANDIS and not e["origin"]:
        f["origin"] = e["place"]
    if intent == "price_today" and e["target"] and not e["place"]:
        f["place"] = e["target"]
    f["src"] = src
    if not cnt and f["quantity_qtl"] and src.get("quantity_qtl") == "context" and prev.get("count"):
        for k in ("count", "unit", "unit_kg"):   # a carried quantity keeps its "20 man x 40 kg" origin
            f[k] = prev.get(k)
        f["unit_conv"] = bool(prev.get("ask") and prev.get("unit_kg"))   # the answer right after the questions
    elif not cnt and not f["quantity_qtl"] and prev.get("count") and not prev.get("unit_kg") and keep:
        f["count"], f["unit"] = prev["count"], prev["unit"]   # still waiting for the size
    _details(f, prev, message, intent)
    f["new_info"] = any(v == "message" for v in src.values()) or bool(f["matched"])
    f["asked_origin"] = bool(prev.get("asked_origin") or prev.get("ask") == "origin")
    f["ask"] = _needs(f)
    if intent in NON_CONTENT:
        # keep the conversation's details for the next turn without using them in this answer
        for k in ("crop", "quantity_qtl", "origin", "place"):
            if not f.get(k) and prev.get(k):
                f[k] = prev[k]
                src[k] = "context"
        f["last_content"] = prev if prev_content else prev.get("last_content")
    else:
        f["last_content"] = None
    return f


def _details(f: dict, prev: dict, message: str, intent: str):
    """Money target, every crop with its quantity, and the month: from this message, else carried over."""
    import money_target
    import multi_crop
    import seasonality
    same = f["followup"] and prev.get("intent") == intent
    if intent == "money_target":
        f["amount"] = money_target.parse_money_target(message) or (prev.get("amount") if same else None)
    if intent == "multi_crop":
        cq = multi_crop.crop_quantities(message)
        f["crop_qty"] = cq if len(cq) >= 2 else (prev.get("crop_qty") or [] if same else cq)
    if intent == "truck_share":
        import truck_share
        sh = truck_share.parse_shares(message)
        if not sh["shares"] and f["quantity_qtl"] and src_qty_from_message(f):
            sh = truck_share.parse_shares(f"{f['quantity_qtl']:g} quintal")
        if not sh["shares"] and same and prev.get("shares"):
            sh = {"shares": prev["shares"], "farmers": prev.get("farmers"), "split": prev.get("split")}
        k = truck_share.farmers_in(message) or (prev.get("farmers") if same else None)
        if sh["shares"] and sh["split"] != "given" and k and k != len(sh["shares"]):
            total = sum(sh["shares"])          # "3 kisan" said in another turn than the quintals
            sh = {"shares": [round(total / k, 2)] * k, "farmers": k, "split": "equal"}
        f["shares"], f["farmers"], f["split"] = sh["shares"], sh["farmers"] or k, sh.get("split")
        if f["shares"]:
            f["quantity_qtl"] = round(sum(f["shares"]), 2)
    if intent == "season":
        held = f.get("sub") == "hold" and prev.get("intent") == "season" and prev.get("sub") == "hold"
        f["month"] = seasonality.month_in(message) or (prev.get("month") if same or held else None)


def src_qty_from_message(f: dict) -> bool:
    return (f.get("src") or {}).get("quantity_qtl") == "message"


def _origin_need(f: dict):
    """The farmer's mandi is asked once per conversation; after that Amritsar is assumed (and said)."""
    if f.get("origin"):
        return None
    return None if f.get("asked_origin") else "origin"


def _needs(f: dict):
    """The ONE missing detail this intent truly needs, or None."""
    intent, sub = f.get("intent"), f.get("sub")
    if f.get("count") and not f.get("unit_kg") and intent in CONTENT:
        return "unit_size"   # "20 man" / "100 bori": the size differs by place, so ask before any price
    if intent in ("where_to_sell", "sell_or_wait"):
        return "crop" if not f.get("crop") else _origin_need(f)
    if intent == "earnings":
        if not f.get("crop"):
            return "crop"
        if not f.get("quantity_qtl") and not f.get("target") and len(f.get("prices") or []) < 2:
            return "quantity"
        return _origin_need(f)
    if intent in ("trend", "storage"):
        return "crop" if not f.get("crop") else None
    if intent == "cost" and sub == "spoilage":
        return "crop" if not f.get("crop") else None
    if intent == "money_target":
        return "crop" if not f.get("crop") else _origin_need(f)
    if intent == "truck_share":   # the loads, then the crop (for the best market), then the mandi once
        if not f.get("shares"):
            return "quantity"
        return "crop" if not f.get("crop") and not f.get("target") else _origin_need(f)
    if intent == "multi_crop":
        return None   # answered at once for every crop (Amritsar assumed and said if no mandi is known)
    if intent == "season":
        return "crop" if not f.get("crop") else None
    if intent == "offer_check":  # the crop, then the mandi of the offer (asked once; Amritsar assumed after)
        if not f.get("crop"):
            return "crop"
        return None if f.get("place") else _origin_need(f)
    return None


def understand(message: str, history: list | None = None, lang: str = "en", pending=None) -> dict:
    """Frame of the farmer's message with details from the conversation (see module docstring)."""
    prev = _empty()
    for h in (history or [])[-10:]:
        if h.get("role") == "user" and (h.get("content") or "").strip():
            try:
                prev = _step(prev, h["content"])
            except Exception:  # pragma: no cover - one odd old turn never blocks the answer
                continue
    pend = clean_pending(pending)
    if pend and prev.get("intent") not in CONTENT:
        # the browser's open question survives even when the history was trimmed
        prev = {**_empty(), "intent": pend["intent"], "sub": pend.get("sub"), "crop": pend["crop"],
                "quantity_qtl": pend["quantity_qtl"], "origin": pend["origin_mandi"], "target": pend.get("target"),
                "ask": pend["ask"], "prices": parse_prices(pend["text"]) if pend["intent"] in ("earnings", "offer_check") else [],
                "count": pend["count"] if pend["unit"] else None, "unit": pend["unit"]}
        _details(prev, {}, pend["text"], pend["intent"])
    f = _step(prev, message, pend["ask"] if pend else None)
    f["previous"] = prev
    f["retry"] = bool(pend and f["ask"] and f["ask"] == pend.get("ask") and f["intent"] == pend["intent"]
                      and not f.get("new_info"))
    return f


def clean_pending(pending) -> dict | None:
    """Validate the open question the browser sent back (never trust it)."""
    if not isinstance(pending, dict):
        return None
    legacy = {"profit": "earnings", "mandi_profit": "earnings", "best_time": "sell_or_wait",
              "forecast": "price_today", "live_price": "price_today", "nearby": "mandi_info"}
    intent = legacy.get(pending.get("intent"), pending.get("intent"))
    if intent not in CONTENT:
        return None
    crop = canonical_crop(pending.get("crop")) if pending.get("crop") else None
    origin = canonical_mandi(pending.get("origin_mandi"), SUPPORTED_BUY_MANDIS) if pending.get("origin_mandi") else None
    target = canonical_mandi(pending.get("target"), SUPPORTED_SELL_MANDIS) if pending.get("target") else None
    try:
        qty = float(pending.get("quantity_qtl"))
        qty = qty if 0 < qty <= MAX_QTY else None
    except (TypeError, ValueError):
        qty = None
    sub = pending.get("sub") if isinstance(pending.get("sub"), str) and len(pending["sub"]) < 20 else None
    return {"intent": intent, "sub": sub, "text": str(pending.get("text") or "")[:500],
            "crop": crop if crop in SUPPORTED_CROPS else None, "quantity_qtl": qty, "origin_mandi": origin,
            "target": target, "ask": pending.get("ask") if pending.get("ask") in ASKS else None,
            "count": _num(pending.get("count"), MAX_QTY * 10), "unit": pending.get("unit") if pending.get("unit") in COUNT_UNITS else None}


ASKS = ("crop", "quantity", "origin", "unit_size")


def _num(v, top):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if 0 < v <= top else None


# Old offline_bot intent names, for the cards / chips / LLM hints that still use them.
LEGACY = {"price_today": "live_price", "mandi_overview": "mandi_overview", "compare": "mandi_overview",
          "trend": "forecast", "where_to_sell": "where_to_sell", "earnings": "profit", "sell_or_wait": "best_time",
          "cost": "cost", "storage": "best_time", "msp": "msp", "mandi_info": "nearby", "smalltalk": "general",
          "out_of_scope": "general", "unclear": "general", "offer_check": "where_to_sell", "distress": "general",
          "multi_crop": "where_to_sell", "season": "best_time", "money_target": "where_to_sell", "truck_share": "cost",
          "paperwork": "general", "trust": "model_info"}
