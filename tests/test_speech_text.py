"""speech_text.speakable: offline replies become plain spoken prose with the same numbers."""
import re

import pytest

from speech_text import speakable

REPLIES = [
    ("✅ **Best: Jaipur, you get about ₹29,844 (₹1,492.18/qtl)** for 20 quintal. Locally: ₹13,126 "
     "(₹656.30/qtl) at Rayya APMC (Amritsar district).\nWhy: ₹1,700/qtl there (9 Dec 2026); after freight "
     "(640 km, 2× mini truck (10 qtl)), fee, loading and transit loss (₹207.82/qtl) you still get ₹16,718 more."),
    ("✅ **सबसे अच्छा: जयपुर, आपको लगभग ₹29,844 मिलेंगे (₹1,492.18/क्विंटल)** 20 क्विंटल पर।\n"
     "क्यों: भाड़ा (640 किमी, 2× छोटा हाथी (10 क्विंटल)), मॉडल अनुमान ₹2,788/क्विंटल, ±3.44%।"),
    ("✅ **ਸਭ ਤੋਂ ਵਧੀਆ: ਅੰਮ੍ਰਿਤਸਰ, ਤੁਹਾਨੂੰ ਲਗਭਗ ₹1,15,218 ਮਿਲਣਗੇ (₹3,840.60/ਕੁਇੰਟਲ)**\n"
     "ਭਾੜਾ (82 ਕਿ.ਮੀ.), 🌧️ ਮੀਂਹ ਦੀ ਸੰਭਾਵਨਾ (80%)\nਸਰੋਤ: ਐਗਮਾਰਕਨੈੱਟ (data.gov.in) ਭਾਅ + ਸਾਡਾ ਖਰਚਾ ਮਾਡਲ।"),
    ("🍅 **Tomato at Ludhiana: ₹1,900/qtl** (28 Nov 2026) ↑\n↓ ₹1,000 down (34.5%) since the same week "
     "last year: was ₹2,900 on 8 Dec 2025 – 13 Dec 2025."),
    "🚚 **Amritsar → Delhi (450 km), 25 quintal: freight about ₹2,475 (₹99/qtl)** by 1× tempo (25 qtl).",
    "Net: -₹1,250 if you sell in Delhi. 20 man × 40 kg = 8 quintal.",
]


def _numbers_in_reply(text):
    """Numbers as they must be heard: money -> rupees (+ non-zero paise), grouping commas dropped."""
    def money(m):
        whole, dec = m.group(1).replace(",", ""), m.group(2)
        paise = int((dec + "0")[:2]) if dec else 0
        return f" {whole} " + (f" {paise} " if paise else "")
    t = re.sub(r"https?://\S+|\b[\w-]+(?:\.[\w-]+)*\.(?:in|com|org)\b", " ", text)
    t = re.sub(r"₹\s?(\d{1,3}(?:,\d{2,3})+|\d+)(?:\.(\d{1,2}))?", money, t)
    t = re.sub(r"(?<=\d),(?=\d{2,3}\b)", "", t)
    return re.findall(r"\d+(?:\.\d+)?", t)


@pytest.mark.parametrize("reply", REPLIES)
def test_same_numbers(reply):
    assert re.findall(r"\d+(?:\.\d+)?", speakable(reply)) == _numbers_in_reply(reply)


@pytest.mark.parametrize("reply", REPLIES)
def test_no_symbols_left(reply):
    s = speakable(reply)
    for ch in "₹↑↓→×±%*()+–🌧🍅🚚✅/":
        assert ch not in s, (ch, s)
    assert "data.gov" not in s and "qtl" not in s


def test_words_per_language():
    assert "29844 rupees, that is 1492 rupees 18 paise per quintal" in speakable(REPLIES[0])
    assert "9 December 2026" in speakable(REPLIES[0])
    assert "640 kilometres" in speakable(REPLIES[0])
    hi = speakable(REPLIES[1])
    assert "1492 रुपये 18 पैसे प्रति क्विंटल" in hi and "640 किलोमीटर" in hi and "3.44 प्रतिशत" in hi
    pa = speakable(REPLIES[2])
    assert "115218 ਰੁਪਏ" in pa and "82 ਕਿਲੋਮੀਟਰ" in pa and "80 ਪ੍ਰਤੀਸ਼ਤ" in pa and "ਅਤੇ" in pa
    assert "Amritsar to Delhi" in speakable(REPLIES[4])
    assert "8 December 2025 to 13 December 2025" in speakable(REPLIES[3])
    assert "minus 1250 rupees" in speakable(REPLIES[5]) and "20 man times 40 kilo" in speakable(REPLIES[5])


def test_each_line_is_a_sentence():
    for line in speakable(REPLIES[3]).splitlines():
        assert line[-1] in ".!?।"


def test_run_chat_adds_speech():
    import chat_engine
    out = chat_engine.run_chat("where should I sell 20 quintal potato from Amritsar", [], "speech-test", lang="en")
    assert out["reply"] and out["speech"]
    assert "₹" not in out["speech"] and "**" not in out["speech"]
