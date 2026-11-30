"""Server-side read-aloud (tts_server.py): no network, the HTTP fetch is replaced."""

import tts_server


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
