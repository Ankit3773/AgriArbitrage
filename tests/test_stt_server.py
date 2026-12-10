"""Offline speech-to-text (stt_server.py) and POST /api/stt / GET /api/health in dashboard.py.

Sample audio (tests/fixtures/audio, 16 kHz mono 16-bit WAV, made with macOS `say`):
  en.wav  "What is the potato price in Amritsar today"   (Rishi, en-IN)
  hi.wav  "आज अमृतसर में आलू का भाव क्या है"                (Lekha, hi-IN)
  pa.wav  a Punjabi sentence read by the Hindi voice (no Punjabi voice on macOS); Punjabi has no
          offline model, so this file only checks the "not supported" answer.

Most tests replace the recognizer with a stub, so they run without Vosk. test_real_vosk_* run
only when `pip install vosk` and `python3 stt_setup.py` have been done on this machine.
"""

import io
import json
import threading
import urllib.error
import urllib.request
import wave
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

import stt_server

AUDIO = Path(__file__).resolve().parent / "fixtures" / "audio"
SAMPLES = {"en": AUDIO / "en.wav", "hi": AUDIO / "hi.wav", "pa": AUDIO / "pa.wav"}
STUB_TEXT = {"en": "what is the potato price in amritsar today", "hi": "आज अमृतसर में आलू का भाव क्या है"}


@pytest.fixture
def stub_engine(monkeypatch):
    """Pretend Vosk + the en/hi models are installed; the recognizer returns STUB_TEXT."""
    calls = []
    monkeypatch.setenv("STT_SERVER", "1")
    monkeypatch.setattr(stt_server, "installed", lambda: True)
    monkeypatch.setattr(stt_server, "_model_present", lambda path: True)

    def fake(pcm, rate, lang):
        calls.append((len(pcm), rate, lang))
        return "  " + STUB_TEXT[lang] + "  "
    monkeypatch.setattr(stt_server, "_recognize", fake)
    stt_server._hits.clear()
    return calls


@pytest.fixture
def server(monkeypatch):
    import dashboard
    monkeypatch.setattr(stt_server, "internet_ok", lambda *a, **k: False)   # never touch the network
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), dashboard.DashboardHandler)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield "http://127.0.0.1:%d" % httpd.server_address[1]
    httpd.shutdown()
    httpd.server_close()


def post(url, data, ctype="audio/wav"):
    req = urllib.request.Request(url, data=data, method="POST", headers={"Content-Type": ctype})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def wav_bytes(seconds=1.0, rate=16000, channels=1, width=2):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(b"\x00" * int(seconds * rate) * channels * width)
    return buf.getvalue()


# ── the sample files themselves ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("lang", ["en", "hi", "pa"])
def test_sample_files_are_16k_mono_wav(lang):
    pcm, rate, seconds = stt_server.read_wav(SAMPLES[lang].read_bytes())
    assert rate == 16000 and 1.5 < seconds < 5 and len(pcm) == int(round(seconds * rate)) * 2


# ── module ──────────────────────────────────────────────────────────────────────────────

def test_language_support_matches_the_vosk_model_list():
    # Vosk has en-in and hi models, no Punjabi model (https://alphacephei.com/vosk/models).
    assert set(stt_server.MODELS) == {"en", "hi"}
    assert stt_server.lang_status("pa") == "unsupported"
    assert stt_server.lang_status("fr") == "unsupported"


def test_status_without_vosk(monkeypatch):
    monkeypatch.setattr(stt_server, "installed", lambda: False)
    st = stt_server.status()
    assert st["langs"] == {"en": "not_installed", "hi": "not_installed", "pa": "unsupported"}
    assert st["ready"] == []


def test_status_without_model(monkeypatch):
    monkeypatch.setattr(stt_server, "installed", lambda: True)
    monkeypatch.setattr(stt_server, "MODEL_DIR", "/nonexistent/models/vosk")
    assert stt_server.lang_status("en") == "no_model"


def test_disabled_by_env(monkeypatch):
    monkeypatch.setenv("STT_SERVER", "0")
    assert stt_server.lang_status("en") == "disabled"


@pytest.mark.parametrize("lang", ["en", "hi"])
def test_transcribe_samples(stub_engine, lang):
    out = stt_server.transcribe(SAMPLES[lang].read_bytes(), lang)
    assert out["text"] == STUB_TEXT[lang] and out["lang"] == lang and out["engine"] == "vosk"
    assert stub_engine[-1][1:] == (16000, lang)


def test_bad_audio_rejected(stub_engine):
    for data, code in [(b"", "no_audio"), (b"not a wav file at all", "bad_audio"),
                       (wav_bytes(width=1), "bad_audio"), (wav_bytes(0.1), "too_short"),
                       (wav_bytes(31, rate=8000), "too_long")]:
        with pytest.raises(stt_server.SttError) as e:
            stt_server.transcribe(data, "en")
        assert e.value.code == code
    assert not stub_engine


def test_stereo_is_downmixed(stub_engine):
    stt_server.transcribe(wav_bytes(1.0, channels=2), "en")
    assert stub_engine[-1][0] == 16000 * 2      # 1 s of 16-bit mono


# ── HTTP endpoint ───────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("lang", ["en", "hi"])
def test_api_stt_samples(server, stub_engine, lang):
    status, body = post(f"{server}/api/stt?lang={lang}", SAMPLES[lang].read_bytes())
    assert status == 200 and body["text"] == STUB_TEXT[lang] and body["lang"] == lang


def test_api_stt_punjabi_says_unsupported(server, stub_engine):
    status, body = post(f"{server}/api/stt?lang=pa", SAMPLES["pa"].read_bytes())
    assert status == 422 and body == {"error": "unsupported"}
    assert not stub_engine


def test_api_stt_not_installed(server, monkeypatch):
    monkeypatch.setattr(stt_server, "installed", lambda: False)
    status, body = post(f"{server}/api/stt?lang=en", SAMPLES["en"].read_bytes())
    assert status == 503 and body == {"error": "not_installed"}


def test_api_stt_bad_audio_and_rate_limit(server, stub_engine, monkeypatch):
    status, body = post(f"{server}/api/stt?lang=en", b"garbage" * 10)
    assert status == 400 and body == {"error": "bad_audio"}
    monkeypatch.setattr(stt_server, "RATE_LIMIT", 1)
    stt_server._hits.clear()
    assert post(f"{server}/api/stt?lang=en", SAMPLES["en"].read_bytes())[0] == 200
    assert post(f"{server}/api/stt?lang=en", SAMPLES["en"].read_bytes()) == (429, {"error": "rate_limited"})


def test_api_stt_engine_crash_is_a_clean_500(server, stub_engine, monkeypatch):
    def boom(*a):
        raise RuntimeError("model file broken")
    monkeypatch.setattr(stt_server, "_recognize", boom)
    assert post(f"{server}/api/stt?lang=en", SAMPLES["en"].read_bytes()) == (500, {"error": "stt_failed"})


# ── /api/health voice indicator ─────────────────────────────────────────────────────────

def get_json(url):
    with urllib.request.urlopen(url, timeout=10) as r:
        return json.loads(r.read())


def test_health_voice_offline_ready(server, stub_engine):
    v = get_json(f"{server}/api/health")["voice"]
    assert v["status"] == "offline-ready" and v["internet"] is False
    assert v["stt"]["ready"] == ["en", "hi"] and v["stt"]["langs"]["pa"] == "unsupported"


def test_health_voice_not_available(server, monkeypatch):
    monkeypatch.setattr(stt_server, "installed", lambda: False)
    assert get_json(f"{server}/api/health")["voice"]["status"] == "not available"


def test_health_voice_online(server, monkeypatch):
    monkeypatch.setattr(stt_server, "internet_ok", lambda *a, **k: True)
    monkeypatch.setenv("TTS_SERVER", "1")
    assert get_json(f"{server}/api/health")["voice"]["status"] == "online"


def test_voice_order_js_is_served(server):
    with urllib.request.urlopen(f"{server}/voice_order.js", timeout=10) as r:
        js = r.read().decode()
    assert "pickMicPath" in js and "AgriVoice" in js


# ── real Vosk (only where it is installed and the models are downloaded) ────────────────

def _real_ready(lang):
    return stt_server.lang_status(lang) == "ready"


@pytest.mark.parametrize("lang,word", [("en", "potato"), ("hi", "आलू")])
def test_real_vosk_sample(lang, word):
    if not _real_ready(lang):
        pytest.skip("vosk or its model is not installed (pip install vosk && python3 stt_setup.py)")
    out = stt_server.transcribe(SAMPLES[lang].read_bytes(), lang)
    assert out["text"], out
    assert word in out["text"] or "amritsar" in out["text"].lower() or "अमृतसर" in out["text"], out
