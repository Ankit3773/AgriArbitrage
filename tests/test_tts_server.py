"""Server-side read-aloud (tts_server.py): no network, the HTTP fetch / edge-tts are replaced."""

import sys
import types

import pytest

import tts_server


@pytest.fixture(autouse=True)
def _google_only_by_default(monkeypatch):
    # The Google-engine tests must not reach a real edge-tts install on the dev machine.
    monkeypatch.setenv("TTS_ENGINE", "google")
    monkeypatch.setattr(tts_server, "_edge_names", None)
    tts_server._cache.clear()


def _fake_fetch(calls):
    def fetch(part, tl, tld):
        calls.append((part, tl, tld))
        return b"ID3" + b"\x00" * 300
    return fetch


def test_synthesize_languages_and_text_unchanged(monkeypatch):
    calls = []
    monkeypatch.setattr(tts_server, "_fetch", _fake_fetch(calls))
    tts_server._cache.clear()
    for lang, tl, tld in [("en", "en", "co.in"), ("hi", "hi", "com"), ("pa", "pa", "com")]:
        audio = tts_server.synthesize("1400 rupees per quintal, 648 km", lang)
        assert audio and audio.startswith(b"ID3")
        assert calls[-1] == ("1400 rupees per quintal, 648 km", tl, tld)


def test_long_text_split_on_spaces_numbers_intact(monkeypatch):
    calls = []
    monkeypatch.setattr(tts_server, "_fetch", _fake_fetch(calls))
    tts_server._cache.clear()
    text = " ".join(["123456 rupees"] * 30)
    tts_server.synthesize(text, "en")
    assert len(calls) > 1
    assert all(len(p) <= tts_server.MAX_PART for p, _, _ in calls)
    assert all("123456" in p for p, _, _ in calls)


def test_cache_avoids_second_fetch(monkeypatch):
    calls = []
    monkeypatch.setattr(tts_server, "_fetch", _fake_fetch(calls))
    tts_server._cache.clear()
    tts_server.synthesize("नमस्ते", "hi")
    tts_server.synthesize("नमस्ते", "hi")
    assert len(calls) == 1


def test_failure_and_disabled_return_none(monkeypatch):
    def boom(part, tl, tld):
        raise RuntimeError("offline")
    monkeypatch.setattr(tts_server, "_fetch", boom)
    tts_server._cache.clear()
    assert tts_server.synthesize("hello", "en") is None
    monkeypatch.setenv("TTS_SERVER", "0")
    assert tts_server.synthesize("hello", "en") is None
    assert tts_server.synthesize("", "en") is None


def test_rate_limit():
    ip = "test-ip-tts"
    tts_server._hits.pop(ip, None)
    assert all(tts_server.allow(ip) for _ in range(tts_server.RATE_LIMIT))
    assert tts_server.allow(ip) is False


def _fake_edge(monkeypatch, voices, fail=False):
    """Install a fake edge_tts module; returns the list of (text, voice, rate) it was asked for."""
    asked = []
    mod = types.ModuleType("edge_tts")

    async def list_voices():
        return [{"ShortName": v} for v in voices]

    class Communicate:
        def __init__(self, text, voice, rate="+0%"):
            asked.append((text, voice, rate))

        async def stream(self):
            if fail:
                raise RuntimeError("edge down")
            yield {"type": "WordBoundary"}
            yield {"type": "audio", "data": b"EDGE" + b"\x00" * 300}

    mod.list_voices = list_voices
    mod.Communicate = Communicate
    monkeypatch.setitem(sys.modules, "edge_tts", mod)
    monkeypatch.setenv("TTS_ENGINE", "auto")
    return asked


def test_edge_neural_voice_used_first(monkeypatch):
    asked = _fake_edge(monkeypatch, ["en-IN-NeerjaNeural", "en-IN-NeerjaExpressiveNeural",
                                     "hi-IN-SwaraNeural"])
    audio, engine = tts_server.synthesize_with_engine("1400 rupees per quintal", "en")
    assert engine == "edge" and audio.startswith(b"EDGE")
    assert asked[-1][:2] == ("1400 rupees per quintal", "en-IN-NeerjaExpressiveNeural")
    tts_server.synthesize_with_engine("1400 रुपये", "hi")
    assert asked[-1][:2] == ("1400 रुपये", "hi-IN-SwaraNeural")


def test_punjabi_without_neural_voice_uses_google(monkeypatch):
    _fake_edge(monkeypatch, ["hi-IN-SwaraNeural"])
    calls = []
    monkeypatch.setattr(tts_server, "_fetch", _fake_fetch(calls))
    audio, engine = tts_server.synthesize_with_engine("ਮੰਡੀ 1400", "pa")
    assert engine == "google" and calls[-1][1] == "pa"


def test_punjabi_override_to_hindi_voice_transliterates(monkeypatch):
    asked = _fake_edge(monkeypatch, ["hi-IN-SwaraNeural"])
    monkeypatch.setenv("TTS_VOICE_PA", "hi-IN-SwaraNeural")
    audio, engine = tts_server.synthesize_with_engine("ਸ਼ੁੱਧ ਮੁਨਾਫ਼ਾ 1400 ਰੁਪਏ", "pa")
    assert engine == "edge"
    assert asked[-1][0] == "शुध्ध मुनाफ़ा 1400 रुपए"   # addak doubles the consonant
    assert "1400" in asked[-1][0]


def test_edge_failure_falls_back_to_google(monkeypatch):
    _fake_edge(monkeypatch, ["en-IN-NeerjaNeural"], fail=True)
    calls = []
    monkeypatch.setattr(tts_server, "_fetch", _fake_fetch(calls))
    audio, engine = tts_server.synthesize_with_engine("hello", "en")
    assert engine == "google" and audio.startswith(b"ID3")
