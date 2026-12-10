/*
 * voice_order.js — which mic / read-aloud path AgriBot uses, as pure functions.
 * Served by dashboard.py as /voice_order.js (window.AgriVoice) and tested with node
 * (tests/test_voice_order.py). No DOM, no network: the chat script gathers the facts.
 *
 * Mic order:   on-device Web Speech  ->  Google's Web Speech (only while online)
 *              ->  local /api/stt (Vosk, offline)  ->  "please type your question".
 * Voice order: server voice /api/tts (edge-tts / Google, only while online)
 *              ->  browser voice with localService === true  ->  for Punjabi a local Hindi
 *              voice (one-time note)  ->  a network browser voice while online  ->  none.
 */
(function (root) {
  'use strict';

  // Web Speech language tags to try for on-device recognition, best first.
  // Chrome's on-device packs may only exist for en-US; it understands Indian English too.
  var SR_CANDIDATES = {en: ['en-IN', 'en-US'], hi: ['hi-IN'], pa: ['pa-IN']};

  function srCandidates(lang) { return (SR_CANDIDATES[lang] || SR_CANDIDATES.en).slice(); }

  /*
   * caps: {
   *   srLocal:   'available' | 'downloadable' | 'downloading' | 'unavailable' | null (no API)
   *   srLocalDown: true after on-device recognition failed this session (service-not-allowed ...)
   *   srCloud:   the browser has SpeechRecognition at all
   *   srCloudDown: true for a while after a 'network' error
   *   online:    navigator.onLine
   *   stt:       server /api/stt status for this language ('ready', 'unsupported', 'no_model', ...)
   *   recorder:  MediaRecorder + getUserMedia + AudioContext exist
   * }
   * returns 'sr-local' | 'sr-cloud' | 'stt' | 'type'
   */
  function pickMicPath(caps) {
    caps = caps || {};
    if (caps.srCloud && caps.srLocal === 'available' && !caps.srLocalDown) return 'sr-local';
    if (caps.srCloud && caps.online && !caps.srCloudDown) return 'sr-cloud';
    if (caps.recorder && caps.stt === 'ready') return 'stt';
    return 'type';
  }

  // Why the mic cannot listen (only meaningful when pickMicPath says 'type').
  // 'lang' = no offline engine for this language, 'setup' = offline model not set up,
  // 'browser' = this browser cannot record at all.
  function typeReason(caps) {
    caps = caps || {};
    if (!caps.recorder && !caps.srCloud) return 'browser';
    if (caps.stt === 'unsupported') return 'lang';
    return 'setup';
  }

  // Offer the "Download offline voice pack" button? (SpeechRecognition.install, needs a tap.)
  function offerVoicePack(caps) {
    caps = caps || {};
    return !!(caps.canInstall && caps.online &&
              (caps.srLocal === 'downloadable' || caps.srLocal === 'downloading'));
  }

  /*
   * caps: {online, serverTts (server voice not in back-off), voices: [{lang, localService}], lang}
   * returns {path: 'server' | 'local' | 'local-hi' | 'network' | 'none', note: bool}
   */
  function pickTtsPath(caps) {
    caps = caps || {};
    var lang = caps.lang || 'en';
    if (caps.online && caps.serverTts) return {path: 'server', note: false};
    var voices = caps.voices || [];
    var has = function (code, localOnly) {
      var base = code.split('-')[0];
      return voices.some(function (v) {
        var l = String(v.lang || '').replace('_', '-').toLowerCase();
        return l.split('-')[0] === base && (!localOnly || v.localService === true);
      });
    };
    var code = {en: 'en-IN', hi: 'hi-IN', pa: 'pa-IN'}[lang] || 'en-IN';
    if (has(code, true)) return {path: 'local', note: false};
    if (lang === 'pa' && has('hi-IN', true)) return {path: 'local-hi', note: true};
    if (caps.online && has(code, false)) return {path: 'network', note: false};
    if (caps.online && lang === 'pa' && has('hi-IN', false)) return {path: 'network', note: true};
    return {path: 'none', note: false};
  }

  // Chat header: 'online' | 'offline-ready' | 'not available' for the current language.
  function voiceIndicator(caps) {
    caps = caps || {};
    var mic = pickMicPath(caps);
    var tts = pickTtsPath(caps).path;
    var offMic = pickMicPath({srLocal: caps.srLocal, srLocalDown: caps.srLocalDown, srCloud: caps.srCloud,
                              online: false, stt: caps.stt, recorder: caps.recorder});
    var offTts = pickTtsPath({online: false, voices: caps.voices, lang: caps.lang}).path;
    if (caps.online && mic !== 'type' && tts !== 'none') return 'online';
    if (offMic !== 'type' && offTts !== 'none') return 'offline-ready';
    return 'not available';
  }

  var api = {srCandidates: srCandidates, pickMicPath: pickMicPath, typeReason: typeReason,
             offerVoicePack: offerVoicePack, pickTtsPath: pickTtsPath, voiceIndicator: voiceIndicator};
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.AgriVoice = api;
})(typeof window !== 'undefined' ? window : this);
