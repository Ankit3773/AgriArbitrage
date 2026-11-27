"""
chat_scope.py
=============
Supported-scope helpers for the AgriBot chat layer.

Only crops and mandis that the pipeline actually has data for (config.py:
CROPS, BUY_MANDIS, SELL_MANDIS) are offered. Anything else (Rice, Garlic,
Mumbai, ...) gets a polite "not supported yet" reply in the farmer's language.

Also holds small shared helpers: language detection by script, synonym-based
crop/mandi detection (English, Hinglish, Devanagari, Gurmukhi), Indian number
formatting and the data-source lookup from results/progress_summary.txt.
"""

import re
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
SUMMARY_PATH = BASE_DIR / "results" / "progress_summary.txt"

try:
    from config import BUY_MANDIS, CROPS, DEFAULT_BUY_MANDI, SELL_MANDIS
    SUPPORTED_CROPS = list(CROPS.keys())
    SUPPORTED_BUY_MANDIS = list(BUY_MANDIS.keys())
    SUPPORTED_SELL_MANDIS = list(SELL_MANDIS.keys())
except ImportError:  # keep the chat alive even if config.py cannot be imported
    SUPPORTED_CROPS = ["Potato", "Onion", "Tomato", "Wheat"]
    SUPPORTED_BUY_MANDIS = ["Amritsar", "Jalandhar", "Ludhiana", "Phagwara"]
    SUPPORTED_SELL_MANDIS = ["Delhi", "Chandigarh", "Jaipur"]
    DEFAULT_BUY_MANDI = "Amritsar"

SUPPORTED_MANDIS = SUPPORTED_BUY_MANDIS + SUPPORTED_SELL_MANDIS
LANGS = ("en", "hi", "pa")

# ── Synonyms (canonical config.py name -> words a farmer may type) ──────────
CROP_SYNONYMS = {
    "Potato": ["potato", "potatoes", "aloo", "alu", "आलू", "ਆਲੂ"],
    "Onion":  ["onion", "onions", "pyaz", "pyaaz", "piaz", "pyaj", "kanda", "प्याज", "प्याज़", "ਪਿਆਜ਼", "ਪਿਆਜ"],
    "Tomato": ["tomato", "tomatoes", "tamatar", "tamater", "टमाटर", "ਟਮਾਟਰ"],
    "Wheat":  ["wheat", "gehu", "gehun", "gehoon", "kanak", "गेहूं", "गेहूँ", "गेंहू", "ਕਣਕ"],
}
MANDI_SYNONYMS = {
    "Amritsar":   ["amritsar", "अमृतसर", "ਅੰਮ੍ਰਿਤਸਰ"],
    "Jalandhar":  ["jalandhar", "jalandar", "jullundur", "जालंधर", "ਜਲੰਧਰ"],
    "Ludhiana":   ["ludhiana", "लुधियाना", "ਲੁਧਿਆਣਾ"],
    "Phagwara":   ["phagwara", "फगवाड़ा", "फगवाड़ा", "ਫਗਵਾੜਾ"],
    "Delhi":      ["delhi", "dilli", "new delhi", "azadpur", "दिल्ली", "ਦਿੱਲੀ"],
    "Chandigarh": ["chandigarh", "चंडीगढ़", "चंडीगढ", "ਚੰਡੀਗੜ੍ਹ", "ਚੰਡੀਗੜ"],
    "Jaipur":     ["jaipur", "जयपुर", "ਜੈਪੁਰ"],
}

# Words that name crops / places we have NO data for (rule 9).
UNSUPPORTED_CROP_WORDS = {
    "rice": "Rice", "paddy": "Rice", "chawal": "Rice", "basmati": "Rice", "dhan": "Rice",
    "चावल": "चावल", "धान": "धान", "ਚੌਲ": "ਚੌਲ", "ਝੋਨਾ": "ਝੋਨਾ",
    "garlic": "Garlic", "lahsun": "Garlic", "lehsun": "Garlic", "लहसुन": "लहसुन", "ਲਸਣ": "ਲਸਣ",
    "maize": "Maize", "corn": "Maize", "makka": "Maize", "makki": "Maize", "मक्का": "मक्का", "ਮੱਕੀ": "ਮੱਕੀ",
    "cotton": "Cotton", "kapas": "Cotton", "narma": "Cotton", "कपास": "कपास", "ਕਪਾਹ": "ਕਪਾਹ", "ਨਰਮਾ": "ਨਰਮਾ",
    "sugarcane": "Sugarcane", "ganna": "Sugarcane", "गन्ना": "गन्ना", "ਗੰਨਾ": "ਗੰਨਾ",
    "mustard": "Mustard", "sarson": "Mustard", "सरसों": "सरसों", "ਸਰ੍ਹੋਂ": "ਸਰ੍ਹੋਂ",
    "soybean": "Soybean", "soyabean": "Soybean", "bajra": "Bajra", "jowar": "Jowar",
    "barley": "Barley", "jau": "Barley", "gram": "Gram", "chana": "Gram", "चना": "चना",
    "cauliflower": "Cauliflower", "gobhi": "Cauliflower", "cabbage": "Cabbage", "गोभी": "गोभी",
    "brinjal": "Brinjal", "baingan": "Brinjal", "peas": "Peas", "matar": "Peas",
    "carrot": "Carrot", "gajar": "Carrot", "ginger": "Ginger", "adrak": "Ginger",
    "chilli": "Chilli", "chili": "Chilli", "mirch": "Chilli", "banana": "Banana",
    "apple": "Apple", "mango": "Mango", "capsicum": "Capsicum", "okra": "Okra", "bhindi": "Okra",
    "kinnow": "Kinnow", "moong": "Moong", "masoor": "Masoor",
}
UNSUPPORTED_PLACE_WORDS = {
    "mumbai": "Mumbai", "bombay": "Mumbai", "vashi": "Mumbai", "मुंबई": "मुंबई", "ਮੁੰਬਈ": "ਮੁੰਬਈ",
    "ahmedabad": "Ahmedabad", "अहमदाबाद": "अहमदाबाद",
    "lucknow": "Lucknow", "लखनऊ": "लखनऊ",
    "bangalore": "Bangalore", "bengaluru": "Bangalore", "बेंगलुरु": "बेंगलुरु", "बैंगलोर": "बैंगलोर",
    "pune": "Pune", "पुणे": "पुणे", "kolkata": "Kolkata", "calcutta": "Kolkata", "कोलकाता": "कोलकाता",
    "chennai": "Chennai", "hyderabad": "Hyderabad", "nashik": "Nashik", "lasalgaon": "Lasalgaon",
    "indore": "Indore", "bhopal": "Bhopal", "patna": "Patna", "surat": "Surat", "nagpur": "Nagpur",
    "kanpur": "Kanpur", "agra": "Agra", "varanasi": "Varanasi", "patiala": "Patiala",
    "ਪਟਿਆਲਾ": "ਪਟਿਆਲਾ", "पटियाला": "पटियाला", "bathinda": "Bathinda", "ਬਠਿੰਡਾ": "ਬਠਿੰਡਾ",
    "mohali": "Mohali", "karnal": "Karnal", "panipat": "Panipat", "ambala": "Ambala",
    "sonipat": "Sonipat", "moga": "Moga", "hoshiarpur": "Hoshiarpur", "gurdaspur": "Gurdaspur",
    "pathankot": "Pathankot", "firozpur": "Firozpur", "ferozepur": "Firozpur", "sangrur": "Sangrur",
}

# Localised display names for replies.
LOCAL_NAMES = {
    "hi": {
        "Potato": "आलू", "Onion": "प्याज", "Tomato": "टमाटर", "Wheat": "गेहूं",
        "Amritsar": "अमृतसर", "Jalandhar": "जालंधर", "Ludhiana": "लुधियाना", "Phagwara": "फगवाड़ा",
        "Delhi": "दिल्ली", "Chandigarh": "चंडीगढ़", "Jaipur": "जयपुर",
    },
    "pa": {
        "Potato": "ਆਲੂ", "Onion": "ਪਿਆਜ਼", "Tomato": "ਟਮਾਟਰ", "Wheat": "ਕਣਕ",
        "Amritsar": "ਅੰਮ੍ਰਿਤਸਰ", "Jalandhar": "ਜਲੰਧਰ", "Ludhiana": "ਲੁਧਿਆਣਾ", "Phagwara": "ਫਗਵਾੜਾ",
        "Delhi": "ਦਿੱਲੀ", "Chandigarh": "ਚੰਡੀਗੜ੍ਹ", "Jaipur": "ਜੈਪੁਰ",
    },
}

_DIGITS = str.maketrans("०१२३४५६७८९੦੧੨੩੪੫੬੭੮੯", "01234567890123456789")


def normalize_text(text: str) -> str:
    """Lower-case and turn Devanagari/Gurmukhi digits into ASCII digits."""
    return (text or "").translate(_DIGITS).lower()


def detect_lang(text: str) -> str:
    """'hi' for Devanagari, 'pa' for Gurmukhi, else 'en'."""
    for ch in text or "":
        if "ऀ" <= ch <= "ॿ":
            return "hi"
        if "਀" <= ch <= "੿":
            return "pa"
    return "en"


def local_name(name: str, lang: str) -> str:
    return LOCAL_NAMES.get(lang, {}).get(name, name)


def _contains(text: str, word: str) -> bool:
    """Whole-word match for Latin words, substring match for Indic scripts."""
    if word.isascii():
        return re.search(r"(?<![a-z])" + re.escape(word) + r"(?![a-z])", text) is not None
    return word in text


def _find(text: str, synonyms: dict) -> list:
    """Return canonical names in order of first appearance in text."""
    hits = []
    for canon, words in synonyms.items():
        positions = []
        for w in words:
            if _contains(text, w):
                if w.isascii():
                    m = re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", text)
                    positions.append(m.start())
                else:
                    positions.append(text.find(w))
        if positions:
            hits.append((min(positions), canon))
    return [c for _, c in sorted(hits)]


def find_crops(text: str) -> list:
    return _find(normalize_text(text), CROP_SYNONYMS)


def find_mandis(text: str) -> list:
    return _find(normalize_text(text), MANDI_SYNONYMS)


def find_unsupported(text: str) -> dict:
    """Return {'crops': [...], 'places': [...]} of names we have no data for."""
    t = normalize_text(text)
    crops, places = [], []
    for word, label in UNSUPPORTED_CROP_WORDS.items():
        if _contains(t, word) and label not in crops:
            crops.append(label)
    for word, label in UNSUPPORTED_PLACE_WORDS.items():
        if _contains(t, word) and label not in places:
            places.append(label)
    return {"crops": crops, "places": places}


def canonical_crop(name) -> str | None:
    """Map a crop name/synonym to its config.py name, or None if unsupported."""
    if not name:
        return None
    s = str(name).strip()
    if s.title() in SUPPORTED_CROPS:
        return s.title()
    found = find_crops(s)
    return found[0] if found else None


def canonical_mandi(name, allowed=None) -> str | None:
    """Map a mandi name/synonym to its config.py name, or None if unsupported."""
    if not name:
        return None
    allowed = allowed or SUPPORTED_MANDIS
    s = str(name).strip()
    if s.title() in allowed:
        return s.title()
    found = [m for m in find_mandis(s) if m in allowed]
    return found[0] if found else None


# ── Replies ───────────────────────────────────────────────────────────────────
def supported_list_text(lang: str = "en") -> str:
    crops = ", ".join(local_name(c, lang) for c in SUPPORTED_CROPS)
    buy = ", ".join(local_name(m, lang) for m in SUPPORTED_BUY_MANDIS)
    sell = ", ".join(local_name(m, lang) for m in SUPPORTED_SELL_MANDIS)
    if lang == "hi":
        return f"फसलें: {crops}\nखरीद मंडियाँ (पंजाब): {buy}\nबिक्री मंडियाँ: {sell}"
    if lang == "pa":
        return f"ਫ਼ਸਲਾਂ: {crops}\nਖ਼ਰੀਦ ਮੰਡੀਆਂ (ਪੰਜਾਬ): {buy}\nਵਿਕਰੀ ਮੰਡੀਆਂ: {sell}"
    return f"Crops: {crops}\nBuy mandis (Punjab): {buy}\nSell mandis: {sell}"


def unsupported_reply(items: list, lang: str = "en") -> str:
    if lang == "en":
        names = items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]
    else:
        names = ", ".join(items)
    if lang == "hi":
        head = (f"माफ़ कीजिए, {names} का डेटा अभी उपलब्ध नहीं है। "
                "मैं अभी सिर्फ़ इनके बारे में बता सकता हूँ:")
    elif lang == "pa":
        head = (f"ਮਾਫ਼ ਕਰਨਾ, {names} ਦਾ ਡਾਟਾ ਹਾਲੇ ਉਪਲਬਧ ਨਹੀਂ ਹੈ। "
                "ਮੈਂ ਹਾਲੇ ਸਿਰਫ਼ ਇਹਨਾਂ ਬਾਰੇ ਦੱਸ ਸਕਦਾ ਹਾਂ:")
    else:
        verb, pron = ("is", "it") if len(items) == 1 else ("are", "them")
        head = (f"Sorry, {names} {verb} not supported yet because we have no price data for {pron}. "
                "Right now I can help with:")
    return head + "\n" + supported_list_text(lang)


def scope_check(message: str, lang: str = "en") -> str | None:
    """
    Return a polite 'not supported' reply if the message is about a crop or
    place we have no data for, else None.

    An unsupported crop is only rejected when no supported crop is also named
    ("I grow rice and onion, where to sell onion?" still gets answered).
    An unsupported place is always rejected, since the answer would be about it.
    """
    bad = find_unsupported(message)
    items = []
    if bad["crops"] and not find_crops(message):
        items += bad["crops"]
    if bad["places"]:
        items += bad["places"]
    if not items:
        return None
    return unsupported_reply(items, lang)


# ── Numbers & data source ─────────────────────────────────────────────────────
def fmt_inr(value, decimals: int = 0) -> str:
    """Indian digit grouping: 123456.7 -> '₹1,23,457' (or with decimals)."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return str(value)
    sign = "-" if v < 0 else ""
    v = abs(v)
    s = f"{v:.{decimals}f}"
    whole, _, frac = s.partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups) + "," + tail
    return f"{sign}₹{whole}" + (f".{frac}" if frac else "")


def get_data_source() -> str:
    """'real' / 'synthetic' / 'unknown', read from results/progress_summary.txt (read-only)."""
    try:
        text = SUMMARY_PATH.read_text(encoding="utf-8")
    except OSError:
        return "unknown"
    m = re.search(r"Data source\s*:\s*([a-zA-Z]+)", text)
    return m.group(1).strip().lower() if m else "unknown"
