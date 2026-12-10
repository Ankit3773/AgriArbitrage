"""
stt_server.py — offline speech-to-text for AgriBot's mic (POST /api/stt).

The browser's own Web Speech recognition is used first (on-device if Chrome has the language
pack, else Google's cloud service while online). This module is the fallback that works with
NO internet: the browser records the question, converts it to 16 kHz mono 16-bit WAV, and
posts it here; Vosk (offline Kaldi models) turns it into text.

Engine choice (checked 2026-12-10, see VOICE_TEST_CHECKLIST.md "Offline voice check"):
- Vosk https://alphacephei.com/vosk/models lists vosk-model-small-en-in-0.4 (36 MB, Indian
  English) and vosk-model-small-hi-0.22 (42 MB, Hindi), both Apache 2.0. It lists NO Punjabi model.
- faster-whisper (https://github.com/SYSTRAN/faster-whisper) runs OpenAI Whisper, whose tokenizer
  lists Punjabi, but the Whisper paper's FLEURS table (https://arxiv.org/abs/2212.04356, App. D.2.4)
  gives Punjabi WER 101.5 (base) / 103.6 (small), i.e. unusable, and Hindi 101.1 (base) / 38.4 (small).
  It also needs the compiled ctranslate2 package for this Python, and the small model is ~0.5 GB.
  So Vosk: ~80 MB for both languages, a py3-none wheel, fast on a laptop CPU. Punjabi has no
  offline engine; the UI says so and asks the farmer to type (or use Chrome's own Punjabi pack if
  the browser offers one).

Setup (once, while online):  pip install vosk  &&  python3 stt_setup.py
Models live in models/vosk/<name>/ (git-ignored). STT_SERVER=0 in .env switches this off.
Nothing here ever reaches the network.
"""

import importlib.util
import io
import json
import os
import threading
import time
import wave

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MODEL_DIR = os.path.join(BASE_DIR, "models", "vosk")
MODEL_URL = "https://alphacephei.com/vosk/models/{name}.zip"

# One small model per language. Punjabi: no Vosk model exists (see module docstring).
MODELS = {
    "en": "vosk-model-small-en-in-0.4",
    "hi": "vosk-model-small-hi-0.22",
}
LANGS = ("en", "hi", "pa")

MAX_BYTES = 1_200_000        # 16 kHz x 16-bit mono = 32 kB/s -> ~37 s
MAX_SECONDS = 30.0
MIN_SECONDS = 0.3
RATE_LIMIT = 20              # requests per IP per minute

_models = {}
_model_lock = threading.Lock()
_hits = {}
_hits_lock = threading.Lock()


class SttError(Exception):
    """A request we cannot answer. `code` goes to the browser, `status` is the HTTP status."""

    def __init__(self, code, status=400):
        super().__init__(code)
        self.code = code
        self.status = status


def enabled():
    return os.getenv("STT_SERVER", "1").strip().lower() not in ("0", "false", "no", "off")


def installed():
    try:
        return importlib.util.find_spec("vosk") is not None
    except Exception:
        return False


def model_name(lang):
    """Model folder for a language (.env STT_MODEL_EN / STT_MODEL_HI override), or None."""
    default = MODELS.get(lang)
    if not default:
        return None
    return os.getenv(f"STT_MODEL_{lang.upper()}", default).strip() or default


def model_path(lang):
    name = model_name(lang)
    if not name:
        return None
    return name if os.path.isabs(name) else os.path.join(MODEL_DIR, name)


def _model_present(path):
    # A Vosk model folder has am/ + conf/ (small models) or a final.mdl somewhere inside.
    return bool(path) and os.path.isdir(path) and (
        os.path.isdir(os.path.join(path, "am")) or os.path.isfile(os.path.join(path, "final.mdl")))


def lang_status(lang):
    """ready | unsupported (no offline model for this language) | not_installed | no_model | disabled"""
    if lang not in LANGS or not MODELS.get(lang):
        return "unsupported"
    if not enabled():
        return "disabled"
    if not installed():
        return "not_installed"
    if not _model_present(model_path(lang)):
        return "no_model"
    return "ready"


def status():
    """For /api/health and the browser's mic order."""
    langs = {lg: lang_status(lg) for lg in LANGS}
    return {
        "engine": "vosk",
        "enabled": enabled(),
        "installed": installed(),
        "langs": langs,
        "ready": [lg for lg, s in langs.items() if s == "ready"],
        "models": {lg: model_name(lg) for lg in LANGS if model_name(lg)},
    }


def allow(client_ip):
    now = time.time()
    with _hits_lock:
        recent = [t for t in _hits.get(client_ip, []) if now - t < 60]
        ok = len(recent) < RATE_LIMIT
        if ok:
            recent.append(now)
        _hits[client_ip] = recent
        return ok


def read_wav(data):
    """WAV bytes -> (16-bit mono PCM bytes, sample rate, seconds). Raises SttError('bad_audio')."""
    if not data:
        raise SttError("no_audio")
    if len(data) > MAX_BYTES:
        raise SttError("too_long", 413)
    try:
        with wave.open(io.BytesIO(data), "rb") as w:
            ch, width, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
            frames = w.readframes(n)
    except Exception:
        raise SttError("bad_audio")
    if width != 2 or ch not in (1, 2) or not (8000 <= rate <= 48000):
        raise SttError("bad_audio")
    if ch == 2:  # downmix to mono
        import numpy as np
        a = np.frombuffer(frames, dtype="<i2").reshape(-1, 2).astype("int32")
        frames = (a.sum(axis=1) // 2).astype("<i2").tobytes()
    seconds = len(frames) / 2 / rate
    if seconds > MAX_SECONDS:
        raise SttError("too_long", 413)
    if seconds < MIN_SECONDS:
        raise SttError("too_short")
    return frames, rate, seconds


def _load_model(lang):
    with _model_lock:
        m = _models.get(lang)
        if m is None:
            import vosk
            try:
                vosk.SetLogLevel(-1)
            except Exception:
                pass
            m = vosk.Model(model_path(lang))
            _models[lang] = m
        return m


def _recognize(pcm, rate, lang):
    """Run Vosk on 16-bit mono PCM. Replaced by a stub in tests."""
    import vosk
    rec = vosk.KaldiRecognizer(_load_model(lang), rate)
    step = 8000  # 0.25 s at 16 kHz
    for i in range(0, len(pcm), step):
        rec.AcceptWaveform(pcm[i:i + step])
    return json.loads(rec.FinalResult() or "{}").get("text", "")


def transcribe(data, lang):
    """WAV bytes + 'en'|'hi'|'pa' -> {"text", "lang", "engine", "seconds"}. Raises SttError."""
    lang = (lang or "en").strip().lower()
    st = lang_status(lang)
    if st != "ready":
        raise SttError(st, 422 if st == "unsupported" else 503)
    pcm, rate, seconds = read_wav(data)
    t0 = time.time()
    text = " ".join(str(_recognize(pcm, rate, lang) or "").split())
    return {"text": text[:500], "lang": lang, "engine": "vosk",
            "seconds": round(seconds, 2), "took_s": round(time.time() - t0, 2)}


# ── Voice status for /api/health ─────────────────────────────────────────────────────────
_net = {"at": 0.0, "ok": False}
NET_HOSTS = [("speech.platform.bing.com", 443), ("translate.google.com", 443)]


def internet_ok(ttl=20.0, timeout=1.5):
    """Can the server voice (edge-tts / Google) be reached? Cached for `ttl` seconds."""
    now = time.time()
    if now - _net["at"] < ttl:
        return _net["ok"]
    import socket
    ok = False
    for host, port in NET_HOSTS:
        try:
            socket.create_connection((host, port), timeout=timeout).close()
            ok = True
            break
        except OSError:
            continue
    _net.update(at=now, ok=ok)
    return ok


def voice_health(check_net=True):
    """'online' (server voice reachable) / 'offline-ready' (offline mic model ready) / 'not available'.
    Read-aloud offline uses the browser's own local voices, which only the browser can see, so the
    chat header combines this with what the browser finds."""
    try:
        import tts_server
        tts_on = tts_server.enabled()
    except Exception:
        tts_on = False
    net = internet_ok() if (check_net and tts_on) else False
    stt = status()
    if net:
        state = "online"
    elif stt["ready"]:
        state = "offline-ready"
    else:
        state = "not available"
    return {"status": state, "internet": net, "server_tts": tts_on, "stt": stt}
