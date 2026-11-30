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

Engines, in order (TTS_ENGINE=auto): 1) Microsoft Edge neural voices via the optional
`edge-tts` package (natural sounding: en-IN Neerja, hi-IN Swara), 2) the Google voice above.

Served by dashboard.py as POST /api/tts {text, lang} -> audio/mpeg (header X-TTS-Engine).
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


# ── Neural voices (Microsoft Edge "Read aloud", via the optional edge-tts package) ──────
# Natural-sounding voices, free, no key. Used first when `pip install edge-tts` has been run;
# without it everything falls back to the Google voice above. Override a voice in .env with
# TTS_VOICE_EN / TTS_VOICE_HI / TTS_VOICE_PA (a short name from `edge-tts --list-voices`).
EDGE_VOICES = {
    "en": ["en-IN-NeerjaExpressiveNeural", "en-IN-NeerjaNeural", "en-IN-PrabhatNeural"],
    "hi": ["hi-IN-SwaraNeural", "hi-IN-MadhurNeural"],
    # Punjabi neural voices are not always in the free Edge list; if none is there, Punjabi
    # uses the Google voice (real Punjabi). TTS_VOICE_PA=hi-IN-SwaraNeural instead reads
    # Punjabi with the natural Hindi voice (Gurmukhi converted to Devanagari first).
    "pa": ["pa-IN-VaaniNeural", "pa-IN-OjasNeural"],
}
EDGE_RATE = {"en": "+0%", "hi": "-5%", "pa": "-5%"}
EDGE_TIMEOUT_S = 8
_edge_names = None          # set of available voice short names, fetched once


def _edge_module():
    try:
        import edge_tts  # optional dependency
        return edge_tts
    except Exception:
        return None


def engine_order():
    """TTS_ENGINE=auto (default): edge -> google. 'edge' or 'google' forces one engine."""
    mode = os.getenv("TTS_ENGINE", "auto").strip().lower()
    if mode == "google":
        return ["google"]
    if mode == "edge":
        return ["edge"]
    return ["edge", "google"]


def _run(coro):
    import asyncio
    return asyncio.run(asyncio.wait_for(coro, EDGE_TIMEOUT_S))


def _edge_voice(lang, edge_tts):
    global _edge_names
    override = os.getenv(f"TTS_VOICE_{lang.upper()}", "").strip()
    if override:
        return override
    if _edge_names is None:
        try:
            _edge_names = {v.get("ShortName") for v in _run(edge_tts.list_voices())}
        except Exception:
            return None          # list not reachable now; try again next time
    for name in EDGE_VOICES.get(lang, []):
        if name in _edge_names:
            return name
    return None


def gurmukhi_to_devanagari(s):
    """Same mapping as the browser's gurmukhiToDevanagari(); digits are untouched."""
    out, i = [], 0
    while i < len(s):
        c = ord(s[i])
        if not 0x0A00 <= c <= 0x0A7F:
            out.append(s[i])
        elif c == 0x0A70:
            out.append("\u0902")
        elif c == 0x0A71:
            if i + 1 < len(s) and 0x0A15 <= ord(s[i + 1]) <= 0x0A39:
                out.append(chr(ord(s[i + 1]) - 0x100) + "\u094D")
        elif c == 0x0A72:
            out.append("\u0907")
        elif c == 0x0A73:
            out.append("\u0909")
        elif c < 0x0A74:
            out.append(chr(c - 0x100))
        i += 1
    return "".join(out).replace("\u0938\u093C", "\u0936")


def _edge(text, lang):
    edge_tts = _edge_module()
    if edge_tts is None:
        return None
    voice = _edge_voice(lang, edge_tts)
    if not voice:
        return None
    if lang == "pa" and not voice.startswith("pa-"):
        text = gurmukhi_to_devanagari(text)

    async def collect():
        audio = bytearray()
        comm = edge_tts.Communicate(text, voice, rate=EDGE_RATE.get(lang, "+0%"))
        async for chunk in comm.stream():
            if chunk.get("type") == "audio":
                audio.extend(chunk.get("data") or b"")
        return bytes(audio)

    data = _run(collect())
    return data if len(data) > 200 else None


def _google(text, lang):
    tl, tld = LANG_TLD.get(lang, LANG_TLD["en"])
    # MP3 frames can simply be concatenated, so longer text plays as one clip.
    return b"".join(_fetch(p, tl, tld) for p in _parts(text))


ENGINES = {"edge": _edge, "google": _google}


def synthesize_with_engine(text, lang):
    """Return (mp3_bytes, engine_name) or (None, None). Engines are tried in engine_order()."""
    if not enabled():
        return None, None
    text = " ".join(str(text or "").split())[:MAX_TEXT]
    if not text:
        return None, None
    if lang not in LANG_TLD:
        lang = "en"
    for engine in engine_order():
        key = (engine, lang, text)
        with _lock:
            if key in _cache:
                _cache.move_to_end(key)
                return _cache[key], engine
        try:
            audio = ENGINES[engine](text, lang)
        except Exception:
            audio = None
        if audio:
            with _lock:
                _cache[key] = audio
                while len(_cache) > CACHE_SIZE:
                    _cache.popitem(last=False)
            return audio, engine
    return None, None


def synthesize(text, lang):
    """Return MP3 bytes for `text` in en/hi/pa, or None if unavailable."""
    return synthesize_with_engine(text, lang)[0]


if __name__ == "__main__":
    # Quick check: python3 tts_server.py  -> writes tts_check_<lang>.mp3 to the current folder.
    samples = {
        "en": "Best mandi Jaipur, expected price 1400 rupees per quintal.",
        "hi": "सबसे अच्छी मंडी जयपुर, अनुमानित भाव 1400 रुपये प्रति क्विंटल।",
        "pa": "ਸਭ ਤੋਂ ਵਧੀਆ ਮੰਡੀ ਜੈਪੁਰ, ਅੰਦਾਜ਼ਨ ਭਾਅ 1400 ਰੁਪਏ ਪ੍ਰਤੀ ਕੁਇੰਟਲ।",
    }
    if _edge_module() is None:
        print("edge-tts not installed: using the Google voice. For natural neural voices run:\n"
              "    pip install edge-tts\n")
    for lg, s in samples.items():
        data, engine = synthesize_with_engine(s, lg)
        if data:
            name = f"tts_check_{lg}.mp3"
            with open(name, "wb") as f:
                f.write(data)
            voice = _edge_voice(lg, _edge_module()) if engine == "edge" else "google translate"
            print(f"{lg}: OK via {engine} ({voice}) {len(data)} bytes -> {name}")
        else:
            print(f"{lg}: FAILED (browser voice will be used)")
