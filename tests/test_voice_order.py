"""Mic / read-aloud fallback order (voice_order.js), run with node. Skipped if node is missing.

Mic:   on-device Web Speech -> Google Web Speech (online only) -> local /api/stt -> type.
Voice: server voice (online only) -> local browser voice -> Punjabi: local Hindi voice + note
       -> network voice (online only) -> none.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

JS = Path(__file__).resolve().parent.parent / "voice_order.js"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="node is not installed")


def call(fn, arg):
    script = (f"const V = require({json.dumps(str(JS))});"
              f"process.stdout.write(JSON.stringify(V.{fn}({json.dumps(arg)})));")
    out = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=20, check=True)
    return json.loads(out.stdout)


BASE = {"srCloud": True, "recorder": True, "online": True, "srLocal": "unavailable", "stt": "ready"}


def caps(**kw):
    c = dict(BASE)
    c.update(kw)
    return c


@pytest.mark.parametrize("kw,want", [
    ({"srLocal": "available"}, "sr-local"),                                 # on-device pack: first
    ({"srLocal": "available", "online": False}, "sr-local"),                # ... also with Wi-Fi off
    ({}, "sr-cloud"),                                                       # online, no pack: Google
    ({"srLocal": "downloadable"}, "sr-cloud"),                              # pack not installed yet
    ({"online": False}, "stt"),                                             # Wi-Fi off: local /api/stt
    ({"srLocal": "available", "srLocalDown": True, "online": False}, "stt"),  # pack failed this session
    ({"srCloudDown": True}, "stt"),                                         # 'network' error a moment ago
    ({"srLocal": None, "srCloud": False}, "stt"),                           # Safari / Firefox: no Web Speech
    ({"online": False, "stt": "unsupported"}, "type"),                      # Punjabi offline
    ({"online": False, "stt": "not_installed"}, "type"),                    # vosk not installed
    ({"online": False, "recorder": False}, "type"),                         # cannot record
    ({"srLocal": "available", "srCloud": False}, "stt"),                    # no SpeechRecognition object
])
def test_mic_order(kw, want):
    assert call("pickMicPath", caps(**kw)) == want


def test_type_reason():
    assert call("typeReason", caps(online=False, stt="unsupported")) == "lang"
    assert call("typeReason", caps(online=False, stt="no_model")) == "setup"
    assert call("typeReason", {"srCloud": False, "recorder": False}) == "browser"


def test_offer_voice_pack():
    assert call("offerVoicePack", caps(canInstall=True, srLocal="downloadable")) is True
    assert call("offerVoicePack", caps(canInstall=True, srLocal="available")) is False
    assert call("offerVoicePack", caps(canInstall=True, srLocal="downloadable", online=False)) is False
    assert call("offerVoicePack", caps(canInstall=False, srLocal="downloadable")) is False   # older Chrome


def test_sr_candidates():
    assert call("srCandidates", "en") == ["en-IN", "en-US"]
    assert call("srCandidates", "pa") == ["pa-IN"]


MAC_VOICES = [  # what Chrome on a Mac typically lists
    {"lang": "en-IN", "localService": True},    # Rishi
    {"lang": "hi-IN", "localService": True},    # Lekha
    {"lang": "hi-IN", "localService": False},   # Google हिन्दी (needs internet)
    {"lang": "en-US", "localService": False},   # Google US English
]


@pytest.mark.parametrize("arg,want", [
    ({"online": True, "serverTts": True, "lang": "pa", "voices": MAC_VOICES}, {"path": "server", "note": False}),
    ({"online": False, "serverTts": True, "lang": "hi", "voices": MAC_VOICES}, {"path": "local", "note": False}),
    ({"online": True, "serverTts": False, "lang": "en", "voices": MAC_VOICES}, {"path": "local", "note": False}),
    ({"online": False, "lang": "pa", "voices": MAC_VOICES}, {"path": "local-hi", "note": True}),
    ({"online": False, "lang": "hi", "voices": [{"lang": "hi-IN", "localService": False}]}, {"path": "none", "note": False}),
    ({"online": True, "lang": "hi", "voices": [{"lang": "hi-IN", "localService": False}]}, {"path": "network", "note": False}),
    ({"online": False, "lang": "pa", "voices": []}, {"path": "none", "note": False}),
])
def test_tts_order(arg, want):
    assert call("pickTtsPath", arg) == want


@pytest.mark.parametrize("kw,want", [
    ({"serverTts": True, "voices": MAC_VOICES, "lang": "en"}, "online"),
    ({"online": False, "voices": MAC_VOICES, "lang": "hi"}, "offline-ready"),
    ({"online": False, "voices": MAC_VOICES, "lang": "pa", "stt": "unsupported"}, "not available"),
    ({"online": False, "voices": MAC_VOICES, "lang": "pa", "stt": "unsupported", "srLocal": "available"}, "offline-ready"),
    ({"online": False, "voices": [], "lang": "en"}, "not available"),
])
def test_indicator(kw, want):
    assert call("voiceIndicator", caps(**kw)) == want
