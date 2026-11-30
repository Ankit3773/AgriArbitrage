"""
tts_server.py — clearer read-aloud for AgriBot (server-side text-to-speech).

Browser voices on a Mac are often the small built-in ones (Rishi, Lekha), which sound muffled,
and there is usually no Punjabi voice at all. This module fetches an MP3 for a short piece of
text from Google Translate's public speech endpoint (the same one the gTTS package uses), which
has clear Hindi, Punjabi and Indian-English voices.

- Only `requests` is used (already in requirements.txt); no new dependency.
- Text arrives already cleaned by the browser (no markdown/emoji). This module never changes it,
  so numbers are spoken exactly as the reply shows them.
- Any failure returns None; the browser then falls back to its own speechSynthesis voice.
- Set TTS_SERVER=0 in .env to switch this off (the browser voice is then always used).

Served by dashboard.py as POST /api/tts {text, lang} -> audio/mpeg.
"""

import os
import threading
import time
from collections import OrderedDict

import requests

TTS_URL = "https://translate.google.{tld}/translate_tts"
# en uses the co.in domain for an Indian English accent (same trick as gTTS tld="co.in").
LANG_TLD = {"en": ("en", "co.in"), "hi": ("hi", "com"), "pa": ("pa", "com")}
MAX_PART = 190          # the endpoint rejects text over ~200 characters per request
MAX_TEXT = 600          # one chunk from the browser is ~160 chars; refuse anything huge
TIMEOUT_S = 6
CACHE_SIZE = 300
RATE_LIMIT = 150        # requests per IP per minute (a long reply is ~10 chunks)

_cache = OrderedDict()
_lock = threading.Lock()
_hits = {}
_session = requests.Session()
_session.headers.update({
    "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"),
    "Referer": "https://translate.google.com/",
})


def enabled():
    return os.getenv("TTS_SERVER", "1").strip().lower() not in ("0", "false", "no", "off")


def allow(client_ip):
    """Simple in-memory per-IP limit so the endpoint cannot be used as an open proxy."""
    now = time.time()
    with _lock:
        recent = [t for t in _hits.get(client_ip, []) if now - t < 60]
        if len(recent) >= RATE_LIMIT:
            _hits[client_ip] = recent
            return False
        recent.append(now)
        _hits[client_ip] = recent
        return True


def _parts(text):
    """Split on spaces into pieces the endpoint accepts. Words (and numbers) are never cut."""
    out, cur = [], ""
    for w in text.split():
        if cur and len(cur) + 1 + len(w) > MAX_PART:
            out.append(cur)
            cur = ""
        cur = (cur + " " + w) if cur else w[:MAX_PART]
    if cur:
        out.append(cur)
    return out


def _fetch(part, tl, tld):
    r = _session.get(
        TTS_URL.format(tld=tld),
        params={"ie": "UTF-8", "client": "tw-ob", "tl": tl, "q": part, "ttsspeed": "1"},
        timeout=TIMEOUT_S,
    )
    ctype = r.headers.get("Content-Type", "")
    if r.status_code != 200 or "audio" not in ctype or len(r.content) < 200:
        raise RuntimeError(f"tts http {r.status_code} {ctype} {len(r.content)}B")
    return r.content


def synthesize(text, lang):
    """Return MP3 bytes for `text` in en/hi/pa, or None if unavailable."""
    if not enabled():
        return None
    text = " ".join(str(text or "").split())[:MAX_TEXT]
    if not text:
        return None
    tl, tld = LANG_TLD.get(lang, LANG_TLD["en"])
    key = (tl, text)
    with _lock:
        if key in _cache:
            _cache.move_to_end(key)
            return _cache[key]
    try:
        # MP3 frames can simply be concatenated, so longer text plays as one clip.
        audio = b"".join(_fetch(p, tl, tld) for p in _parts(text))
    except Exception:
        return None
    with _lock:
        _cache[key] = audio
        while len(_cache) > CACHE_SIZE:
            _cache.popitem(last=False)
    return audio


if __name__ == "__main__":
    # Quick check: python3 tts_server.py  -> writes tts_check_<lang>.mp3 to the current folder.
    samples = {
        "en": "Best mandi Jaipur, expected price 1400 rupees per quintal.",
        "hi": "सबसे अच्छी मंडी जयपुर, अनुमानित भाव 1400 रुपये प्रति क्विंटल।",
        "pa": "ਸਭ ਤੋਂ ਵਧੀਆ ਮੰਡੀ ਜੈਪੁਰ, ਅੰਦਾਜ਼ਨ ਭਾਅ 1400 ਰੁਪਏ ਪ੍ਰਤੀ ਕੁਇੰਟਲ।",
    }
    for lg, s in samples.items():
        data = synthesize(s, lg)
        if data:
            name = f"tts_check_{lg}.mp3"
            with open(name, "wb") as f:
                f.write(data)
            print(f"{lg}: OK {len(data)} bytes -> {name}")
        else:
            print(f"{lg}: FAILED (browser voice will be used)")
