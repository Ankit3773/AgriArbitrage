"""
general_chat.py
===============
Offline answers for questions that need no crop (2026-12-02): greetings, thanks, "what can you
do?", off-topic or unclear messages, MSP, and "nearest mandi?" without a crop. Also the repeat
guard's "here is what I can do" reply.

Each answer says what AgriBot can do and gives 3 example questions (also sent as tap chips).
The opener and the examples rotate with the conversation, so two general answers in a row are
never the same text. Every example is a question the offline bot answers with data.
No numbers are made up: MSP and km come from nearest_mandi.py (MSP constant, config distances).
"""

import re

from lang_data import N_EXAMPLES, t

GENERAL_INTENTS = ("greeting", "thanks", "help_me", "general")

GREETING_WORDS = ["hi", "hii", "hello", "helo", "hey", "namaste", "namaskar", "namaskaar", "sat sri akal",
                  "sat shri akal", "sasriakal", "ram ram", "good morning", "good evening", "good afternoon",
                  "नमस्ते", "नमस्कार", "राम राम", "प्रणाम", "ਸਤ ਸ੍ਰੀ ਅਕਾਲ", "ਸਤਿ ਸ੍ਰੀ ਅਕਾਲ", "ਸਤਿ ਸ਼੍ਰੀ ਅਕਾਲ",
                  "ਨਮਸਤੇ", "ਜੀ ਆਇਆਂ"]
THANKS_WORDS = ["thanks", "thank you", "thank u", "thanku", "thx", "dhanyavad", "dhanyawad", "dhanyavaad",
                "shukriya", "shukria", "bahut badhiya", "very good", "great", "ok thanks", "धन्यवाद",
                "शुक्रिया", "बहुत बढ़िया", "ਧੰਨਵਾਦ", "ਸ਼ੁਕਰੀਆ", "ਸ਼ੁਕਰੀਆ", "ਬਹੁਤ ਵਧੀਆ"]
HELP_WORDS = ["what can you do", "what do you do", "help", "madad", "how to use", "how does this work",
              "how do you work", "kya kar sakte", "kya kar sakta", "who are you", "tum kaun", "aap kaun",
              "मदद", "क्या कर सकते", "क्या कर सकता", "आप कौन", "तुम कौन", "ਮਦਦ", "ਕੀ ਕਰ ਸਕਦੇ",
              "ਕੀ ਕਰ ਸਕਦਾ", "ਤੁਸੀਂ ਕੌਣ"]
MSP_WORDS = ["msp", "minimum support", "support price", "samarthan mulya", "samarthan mooly", "समर्थन मूल्य",
             "न्यूनतम समर्थन", "एमएसपी", "ਸਮਰਥਨ ਮੁੱਲ", "ਘੱਟੋ-ਘੱਟ ਸਮਰਥਨ", "ਘੱਟੋ ਘੱਟ ਸਮਰਥਨ", "ਐਮਐਸਪੀ", "ਐੱਮਐੱਸਪੀ"]


def _has(text: str, word: str) -> bool:
    if word.isascii():
        return re.search(r"(?<![a-z])" + re.escape(word) + r"(?![a-z])", text) is not None
    return word in text


def _norm(message: str) -> str:
    from chat_scope import normalize_text
    return normalize_text(message).replace("’", "'")


def asks_msp(message: str) -> bool:
    text = _norm(message)
    return any(_has(text, w) for w in MSP_WORDS)


def kind_of(message: str) -> str | None:
    """'greeting' | 'thanks' | 'help_me' for a message that names no crop/mandi, else None."""
    text = _norm(message)
    if any(_has(text, w) for w in THANKS_WORDS):
        return "thanks"
    if any(_has(text, w) for w in HELP_WORDS):
        return "help_me"
    if any(_has(text, w) for w in GREETING_WORDS):
        return "greeting"
    return None


# ── Rotation ─────────────────────────────────────────────────────────────────
def _assistant_texts(history) -> list:
    return [h.get("content") or "" for h in history or [] if h.get("role") == "assistant"]


def examples(lang: str, history=None, n: int = 3) -> list:
    """n example questions, rotating per turn and skipping ones in the last two bot replies or asked lately."""
    import zlib
    said = _assistant_texts(history)[-2:]
    asked = [h.get("content") or "" for h in history or [] if h.get("role") == "user"][-4:]
    # the browser sends only the last 10 messages: also turn with the last reply's text (stable crc32)
    last = (said or [""])[-1]
    start = (len(_assistant_texts(history)) * n + zlib.crc32(last.encode("utf-8"))) % N_EXAMPLES
    order = [(start + i) % N_EXAMPLES for i in range(N_EXAMPLES)]
    pool = [t(lang, f"ex_{i}") for i in order]
    fresh = [e for e in pool if not any(e in s for s in said) and e not in asked]
    out = fresh[:n]
    for e in pool:  # top up if almost everything was used
        if len(out) >= n:
            break
        if e not in out:
            out.append(e)
    return out


def _opener(kind: str, lang: str, history) -> str:
    prefix = {"greeting": "gen_hello", "thanks": "gen_thanks", "help_me": "gen_help"}.get(kind, "gen_other")
    variants = [t(lang, f"{prefix}_{i}") for i in range(3)]
    last = (_assistant_texts(history) or [""])[-1]
    start = len(_assistant_texts(history)) % 3
    for i in range(3):
        v = variants[(start + i) % 3]
        if v not in last:
            return v
    return variants[start]


def capability_reply(kind: str, lang: str, history=None, lead: str | None = None) -> tuple:
    """(reply text, 3 example questions). lead = an extra first line (e.g. the repeat-guard note)."""
    ex = examples(lang, history)
    lines = [lead] if lead else []
    lines.append(_opener(kind, lang, history))
    if kind != "thanks":  # a "thank you" gets a short answer: no capability list
        lines.append(t(lang, "cap_list"))
    lines.append(t(lang, "cap_try"))
    lines.extend(f"• {e}" for e in ex)
    return "\n".join(lines), ex


def chips(examples_list: list) -> list:
    return [{"label": e, "text": e} for e in examples_list]


def examples_in(reply: str, lang: str) -> list:
    """The example questions a capability reply shows, in reply order (to send the same ones as chips)."""
    reply = reply or ""
    found = [e for e in (t(lang, f"ex_{i}") for i in range(N_EXAMPLES)) if f"• {e}" in reply]
    return sorted(found, key=lambda e: reply.index(f"• {e}"))


def is_capability_text(text: str) -> bool:
    """True for a capability / example-questions reply (its sample crops and quantities are not context)."""
    from lang_data import LANGS
    text = text or ""
    return any(f"{t(lg, 'cap_try')}\n• " in text or t(lg, "cap_list").split("\n")[0] in text for lg in LANGS)


# ── MSP and "nearest mandi?" without a crop ─────────────────────────────────
def msp_reply(crop: str | None, lang: str) -> str:
    from chat_scope import local_name
    from mandi_overview import msp_text
    lines = []
    if crop in (None, "Wheat"):
        lines.append(msp_text(lang))
    if crop and crop != "Wheat":
        lines.append(t(lang, "msp_crop_none", crop=local_name(crop, lang)))
    elif crop is None:
        lines.append(t(lang, "msp_none"))
    return "\n".join(lines)


def nearest_no_crop_reply(center: str, lang: str, n: int = 4) -> str:
    """Config mandis nearest to the farmer's mandi (km from config.py distances), then ask the crop."""
    import nearest_mandi as nm
    from chat_scope import local_name
    dists = [(m, nm._config_km(center, m)) for m in nm.ALL_MANDIS if m != center]
    dists = sorted((d for d in dists if d[1] is not None), key=lambda d: d[1])[:n]
    lines = [t(lang, "nb_head", place=local_name(center, lang))]
    lines += [t(lang, "nb_line", mandi=local_name(m, lang), km=km) for m, km in dists]
    lines.append(t(lang, "nb_ask"))
    return "\n".join(lines)
