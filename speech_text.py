"""
speech_text.py: the spoken version of a chat reply (read-aloud).

The offline (rule-based) answers are written for the eye: symbols (↑ ↓ → × ± – % +),
nested brackets, "₹1,492.18/qtl", "9 Dec 2026", "data.gov.in". Text-to-speech reads that
badly (skips the arrows, says "times", restarts mid-sentence), while Gemini writes plain
prose that sounds natural. speakable() turns any reply into plain spoken prose in its own
language so both sound alike.

Rule: no number changes. Money is said as words with the same value ("₹1,492.18" ->
"1492 rupees 18 paise"); grouping commas are dropped; every other digit stays as written.
Only symbols, markdown, emoji, link text and abbreviations are reworded or removed.

run_chat() adds the result as the "speech" key; the browser reads that instead of "reply".
"""
from __future__ import annotations

import re

# Spoken words per language. "of" joins "₹X (₹Y/qtl)" as "X rupees, that is Y rupees per quintal".
WORDS = {
    "en": {"rupee": "rupees", "paise": "paise", "minus": "minus", "per": "per", "quintal": "quintal",
           "percent": "percent", "to": "to", "and": "and", "times": "times", "pm": "plus or minus",
           "km": "kilometres", "kg": "kilo", "that_is": "that is", "or": "or", "end": "."},
    "hi": {"rupee": "रुपये", "paise": "पैसे", "minus": "माइनस", "per": "प्रति", "quintal": "क्विंटल",
           "percent": "प्रतिशत", "to": "से", "and": "और", "times": "गुणा", "pm": "कम या ज़्यादा",
           "km": "किलोमीटर", "kg": "किलो", "that_is": "यानी", "or": "या", "end": "।"},
    "pa": {"rupee": "ਰੁਪਏ", "paise": "ਪੈਸੇ", "minus": "ਮਾਇਨਸ", "per": "ਪ੍ਰਤੀ", "quintal": "ਕੁਇੰਟਲ",
           "percent": "ਪ੍ਰਤੀਸ਼ਤ", "to": "ਤੋਂ", "and": "ਅਤੇ", "times": "ਗੁਣਾ", "pm": "ਘੱਟ ਜਾਂ ਵੱਧ",
           "km": "ਕਿਲੋਮੀਟਰ", "kg": "ਕਿਲੋ", "that_is": "ਯਾਨੀ", "or": "ਜਾਂ", "end": "।"},
}

MONTHS_EN = {"Jan": "January", "Feb": "February", "Mar": "March", "Apr": "April", "Jun": "June",
             "Jul": "July", "Aug": "August", "Sep": "September", "Sept": "September",
             "Oct": "October", "Nov": "November", "Dec": "December"}

# Unit abbreviations (after money is converted). Longest first.
UNIT_WORDS = {
    "en": [(r"/\s?qtl\b", " per quintal"), (r"\bqtls?\b", "quintal"), (r"\bapprox\.?", "approximately"),
           (r"\bkms?\b", "kilometres"), (r"\bkgs?\b", "kilo"), (r"\be\.g\.", "for example"),
           (r"\bvs\.?(?=\s)", "versus"), (r"\bRs\b\.?", "rupees")],
    "hi": [(r"/\s?क्विंटल", " प्रति क्विंटल"), (r"/\s?qtl\b", " प्रति क्विंटल"), (r"\bqtl\b", "क्विंटल"),
           (r"किमी\.?", "किलोमीटर"), (r"\bkm\b", "किलोमीटर"), (r"\bkg\b", "किलो")],
    "pa": [(r"/\s?ਕੁਇੰਟਲ", " ਪ੍ਰਤੀ ਕੁਇੰਟਲ"), (r"/\s?qtl\b", " ਪ੍ਰਤੀ ਕੁਇੰਟਲ"), (r"\bqtl\b", "ਕੁਇੰਟਲ"),
           (r"ਕਿ\.ਮੀ\.?", "ਕਿਲੋਮੀਟਰ"), (r"\bkm\b", "ਕਿਲੋਮੀਟਰ"), (r"\bkg\b", "ਕਿਲੋ")],
}

_EMOJI = re.compile(
    "[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U00002B00-\U00002BFF\U0001F1E6-\U0001F1FF"
    "⌀-⏿←-⇿⬅-⬇✅❌❓-❗️‍⃣]")
_MONEY = re.compile(r"(?:₹|\bRs\.?)\s?(\d{1,3}(?:,\d{2,3})+|\d+)(?:\.(\d{1,2}))?(?!\d)")
_DOMAIN = re.compile(r"\b[\w-]+(?:\.[\w-]+)*\.(?:in|com|org|net|gov)\b")


def script_lang(text: str) -> str:
    """Language the browser will speak this text in (same rule as detectTextLang in dashboard.py)."""
    if re.search(r"[਀-੿]", text or ""):
        return "pa"
    if re.search(r"[ऀ-ॿ]", text or ""):
        return "hi"
    return "en"


def _money(m, w):
    whole, dec = m.group(1).replace(",", ""), m.group(2)
    s = f"{whole} {w['rupee']}"
    if dec:
        paise = int((dec + "0")[:2])
        if paise:
            s += f" {paise} {w['paise']}"
    return s


def _line(line: str, lang: str) -> str:
    w = WORDS[lang]
    t = line
    t = re.sub(r"https?://\S+", " ", t)
    t = _DOMAIN.sub(" ", t)
    t = re.sub(r"\*\*|__|`+", "", t)
    t = re.sub(r"^\s*#+\s*", "", t)
    t = re.sub(r"^\s*[-*•]\s+", "", t)
    # Arrows: a route arrow between words is "to"; trend arrows (↑ ↓) are already said in words.
    t = re.sub(r"\s*(?:→|->|⟶|➡️?)\s*", f" {w['to']} ", t)
    t = re.sub(r"[↑↓⬆⬇↗↘▲▼]️?", " ", t)
    t = _EMOJI.sub(" ", t)
    # A minus sign before money.
    t = re.sub(r"(^|[\s(:=])[-−](?=\s?(?:₹|Rs))", r"\1" + w["minus"] + " ", t)
    # "₹X (₹Y/qtl)": say the bracket as "that is ..." so it does not sound like a second price.
    t = re.sub(r"(₹\s?\d[\d,.]*)\s*\((₹\s?\d[\d,.]*\s?/\s?\S+)\)", r"\1, " + w["that_is"] + r" \2,", t)
    t = _MONEY.sub(lambda m: _money(m, w), t)
    # Number ranges and date ranges: "8 Dec 2025 – 13 Dec 2025", "10-12".
    t = re.sub(r"\s*[–—]\s*", f" {w['to']} ", t)
    t = re.sub(r"(?<=\d)\s?-\s?(?=\d)", f" {w['to']} ", t)
    t = re.sub(r"(\d)\s?×\s?(?=\d)", r"\1 " + w["times"] + " ", t)
    t = re.sub(r"(\d)\s?[×x]\s", r"\1 ", t)               # "2× mini truck" -> "2 mini truck"
    t = t.replace("×", f" {w['times']} ")
    t = t.replace("±", f" {w['pm']} ")
    t = re.sub(r"\s?%", f" {w['percent']}", t)
    t = re.sub(r"\s\+\s", f" {w['and']} ", t)
    t = re.sub(r"(?<=\d),(?=\d{2,3}\b)", "", t)         # leftover grouping commas
    for pat, rep in UNIT_WORDS[lang]:
        t = re.sub(pat, rep, t)
    if lang == "en":
        t = re.sub(r"\bper kilometres\b", "per kilometre", t)
        t = re.sub(r"\b(" + "|".join(MONTHS_EN) + r")\b\.?", lambda m: MONTHS_EN[m.group(1)], t)
    # Brackets become short pauses; nested ones flatten.
    t = re.sub(r"[()\[\]{}]", ", ", t)
    t = re.sub(r"[*_~|>#\"“”]", " ", t)
    t = re.sub(r"(?<=\D)\s*/\s*(?=\D)", f" {w['or']} ", t)
    # Tidy commas and spaces.
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\s+,", ",", t)
    t = re.sub(r",(\s*,)+", ",", t)
    t = re.sub(r",\s*([.!?:;।])", r"\1", t)
    t = re.sub(r"([:;])\s*,", r"\1", t)
    t = t.strip(" ,")
    return t


def speakable(text: str, lang: str | None = None) -> str:
    """Plain spoken prose for a reply. Each line ends as a sentence, so a line break is a pause."""
    text = str(text or "")
    lg = script_lang(text)
    end = WORDS[lg]["end"]
    out = []
    for raw in text.splitlines():
        s = _line(raw, lg)
        if not re.search(r"[^\W_]", s):
            continue
        if s[-1] not in ".!?।॥:;":
            s += end
        elif s[-1] in ":;":
            s = s[:-1] + end
        out.append(s)
    return "\n".join(out)
