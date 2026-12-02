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
# Written by main_real.py: crop x mandi series with too little real Agmarknet data.
EXCLUSIONS_PATH = BASE_DIR / "results" / "real_data_exclusions.csv"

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
# Synonym maps, unsupported-scope words and local names live in lang_data.py.
from lang_data import (  # noqa: E402  (re-exported for older imports)
    CROP_SYNONYMS, LANGS, LOCAL_NAMES, MANDI_SYNONYMS,
    UNSUPPORTED_CROP_WORDS, UNSUPPORTED_PLACE_WORDS,
)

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


# ── Typo tolerance ("potatoe", "amritsr", "jaipr", "tamatr") ──────────────────
_TOKEN_RE = re.compile(r"[a-z]+")
_FUZZY_MIN_LEN = 5      # short words ("dal", "aur") are never fuzzy-matched
_FUZZY_CUTOFF = 0.8     # difflib ratio; 0.8 lets one wrong/missing letter through


def _known_words() -> set:
    """Every exact Latin word we already understand (fuzzy matching skips these)."""
    words = set()
    for table in (CROP_SYNONYMS, MANDI_SYNONYMS):
        for ws in table.values():
            words.update(w for w in ws if w.isascii())
    words.update(w for w in UNSUPPORTED_CROP_WORDS if w.isascii())
    words.update(w for w in UNSUPPORTED_PLACE_WORDS if w.isascii())
    return words


_KNOWN = _known_words()


def _find_fuzzy(text: str, synonyms: dict) -> list:
    """Closest synonym for each unknown Latin word of 5+ letters (spelling mistakes)."""
    import difflib
    vocab = {w: canon for canon, ws in synonyms.items() for w in ws if w.isascii() and " " not in w}
    hits = []
    for m in _TOKEN_RE.finditer(text):
        tok = m.group(0)
        if len(tok) < _FUZZY_MIN_LEN or tok in _KNOWN:
            continue
        best = difflib.get_close_matches(tok, vocab.keys(), n=1, cutoff=_FUZZY_CUTOFF)
        if best and vocab[best[0]] not in [c for _, c in hits]:
            hits.append((m.start(), vocab[best[0]]))
    return [c for _, c in sorted(hits)]


def _find_tolerant(text: str, synonyms: dict) -> list:
    """Exact synonym matches first; fuzzy matches only for names not already found."""
    exact = _find(text, synonyms)
    extra = [c for c in _find_fuzzy(text, synonyms) if c not in exact]
    return exact + extra


def find_crops(text: str) -> list:
    return _find_tolerant(normalize_text(text), CROP_SYNONYMS)


def find_mandis(text: str) -> list:
    return _find_tolerant(normalize_text(text), MANDI_SYNONYMS)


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


def gap_key() -> str:
    """lang_data key for the live-vs-forecast gap warning ("trained on demo data" only when synthetic)."""
    return "ls_gap" if get_data_source() == "synthetic" else "ls_gap_real"


# ── Real-data exclusions (results/real_data_exclusions.csv) ──────────────────
def excluded_pairs() -> set:
    """
    {(crop, mandi)} with too little real Agmarknet data, from main_real.py's exclusions file.
    Empty unless the data source is real (the synthetic pipeline has every series).
    """
    if get_data_source() != "real":
        return set()
    import csv
    try:
        with open(EXCLUSIONS_PATH, encoding="utf-8", newline="") as f:
            return {(r["crop"], r["mandi"]) for r in csv.DictReader(f)
                    if str(r.get("excluded", "")).strip().lower() in ("true", "1", "yes")}
    except (OSError, KeyError):
        return set()


def supported_mandis_for(crop: str, excluded: set | None = None) -> list:
    excluded = excluded_pairs() if excluded is None else excluded
    return [m for m in SUPPORTED_MANDIS if (crop, m) not in excluded]


def excluded_reply(crop: str, mandi: str, lang: str = "en", excluded: set | None = None) -> str:
    from lang_data import t
    ok = supported_mandis_for(crop, excluded)
    names = dict(crop=local_name(crop, lang), mandi=local_name(mandi, lang))
    if not ok:
        return t(lang, "excluded_none", **names)
    if lang == "en":
        ok_txt = ok[0] if len(ok) == 1 else ", ".join(ok[:-1]) + " and " + ok[-1]
    else:
        ok_txt = ", ".join(local_name(m, lang) for m in ok)
    return t(lang, "excluded", ok=ok_txt, **names)


def excluded_punjab_reply(crop: str, lang: str = "en", excluded: set | None = None) -> str:
    from lang_data import t
    excluded = excluded_pairs() if excluded is None else excluded
    ok = supported_mandis_for(crop, excluded)
    if not ok:
        return t(lang, "excluded_none", crop=local_name(crop, lang), mandi=local_name(DEFAULT_BUY_MANDI, lang))
    sep = ", "
    if lang == "en":
        ok_txt = ok[0] if len(ok) == 1 else ", ".join(ok[:-1]) + " or " + ok[-1]
    else:
        ok_txt = sep.join(local_name(m, lang) for m in ok)
    return t(lang, "excluded_punjab", crop=local_name(crop, lang),
             mandis=sep.join(local_name(m, lang) for m in SUPPORTED_BUY_MANDIS), ok=ok_txt)


def series_check(message: str, history: list | None = None, lang: str = "en",
                 override: dict | None = None) -> str | None:
    """
    Honest reply when the question needs a crop x mandi series that was excluded for lack of real
    data (e.g. Wheat at Amritsar), else None. Checks every mandi named in the message; if none is
    named, the origin mandi the bot would use (from history, or the default Amritsar).
    """
    excluded = excluded_pairs()
    if not excluded:
        return None
    try:
        from offline_bot import parse
        p = parse(message, history or [], lang, override=override)
    except Exception:
        return None
    crop = p.get("crop")
    if not crop:
        return None
    mandis = find_mandis(message)
    if override and override.get("origin_mandi"):
        mandis = [override["origin_mandi"]] + mandis
    if not mandis:
        if p.get("intent") in ("live_price", "model_info"):
            return None  # today's price in every mandi needs no origin mandi
        if not p.get("origin_mandi") and all((crop, m) in excluded for m in SUPPORTED_BUY_MANDIS):
            # No origin given and the crop has no real data at any Punjab mandi (e.g. Wheat):
            # say that, instead of naming the assumed default mandi as if the farmer had chosen it.
            return excluded_punjab_reply(crop, lang, excluded)
        mandis = [p.get("origin_mandi") or DEFAULT_BUY_MANDI]
    for m in mandis:
        if (crop, m) in excluded:
            return excluded_reply(crop, m, lang, excluded)
    return None


def excluded_scope_text() -> str:
    """One line for the LLM system prompt listing the excluded series (real data only)."""
    ex = sorted(excluded_pairs())
    if not ex:
        return ""
    by_crop = {}
    for c, m in ex:
        by_crop.setdefault(c, []).append(m)
    parts = [f"{c} at {', '.join(ms)} (use only: {', '.join(supported_mandis_for(c, set(ex))) or 'none'})"
             for c, ms in by_crop.items()]
    return ("NOT ENOUGH REAL DATA at these mandis (never estimate a price there; instead call "
            "get_nearby_options(crop, mandi, quantity_qtl) and answer from it, never reply only 'no data'): "
            + "; ".join(parts) + ".")


# ── Normalisation for LLM mode ───────────────────────────────────────────────
def canonical_hint(message: str) -> str:
    """
    A short note appended to the farmer's message before it goes to an LLM, so
    Hinglish / Devanagari / Gurmukhi names reach the tools as config.py names
    ("pyaz amritsar se" -> crop=Onion, origin mandi=Amritsar). Empty if nothing found.
    """
    crops = find_crops(message)
    mandis = find_mandis(message)
    parts = []
    if crops:
        parts.append("crop=" + ", ".join(crops))
    origin = [m for m in mandis if m in SUPPORTED_BUY_MANDIS]
    sell = [m for m in mandis if m in SUPPORTED_SELL_MANDIS]
    if origin:
        parts.append("origin mandi=" + ", ".join(origin))
    if sell:
        parts.append("sell mandi=" + ", ".join(sell))
    try:
        from offline_bot import parse_quantity
        qty = parse_quantity(message)
    except Exception:
        qty = None
    if qty:
        parts.append(f"quantity={qty:g} quintal")
    if not parts:
        return ""
    return ("[Recognised from the farmer's words: " + "; ".join(parts)
            + ". Use these exact English names in tool calls.]")


_MONEY_KEY_RE = re.compile(r"price|profit|cost|fee|loss|revenue|rmse|net|_rs(_|$)", re.I)


def add_inr_fields(obj):
    """
    Copy of a tool result where every rupee number also gets a '<key>_inr' text
    twin in Indian format (125000 -> '₹1,25,000'), for the LLM to copy verbatim.
    The raw numbers are kept unchanged.
    """
    if isinstance(obj, list):
        return [add_inr_fields(x) for x in obj]
    if not isinstance(obj, dict):
        return obj
    out = {}
    for k, v in obj.items():
        out[k] = add_inr_fields(v)
        if (isinstance(v, (int, float)) and not isinstance(v, bool)
                and _MONEY_KEY_RE.search(k) and "pct" not in k):
            out[f"{k}_inr"] = fmt_inr(v, 0 if float(v) == int(v) else 2)
    return out


_RUPEE_RE = re.compile(r"(?:₹|\bRs\.?|\bINR)\s?(-?\d[\d,]*(?:\.\d+)?)")


def indianize_rupees(text: str) -> str:
    """
    Rewrite rupee amounts in LLM text into Indian grouping without changing the
    value: 'Rs 125000.5' / '₹125,000.50' -> '₹1,25,000.5' / '₹1,25,000.50'.
    """
    def _fix(m):
        raw = m.group(1).replace(",", "")
        decimals = len(raw.split(".")[1]) if "." in raw else 0
        return fmt_inr(raw, decimals)
    return _RUPEE_RE.sub(_fix, text or "")
