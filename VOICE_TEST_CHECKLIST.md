# Voice test checklist (phase 4)

Manual test for the AgriBot voice layer: mic input and read-aloud. These steps cannot be automated
because they need a real microphone, speakers and browser permission prompts. Run them in **Google
Chrome on the demo laptop** before the class demo, then tick each box.

## Before you start

1. Start the dashboard:
   ```bash
   source .venv/bin/activate && python3 dashboard.py
   ```
2. Open **http://localhost:8000** in Chrome. Use `localhost`, not the LAN IP: Chrome only allows the
   microphone on `localhost` or `https://`. On `http://192.168.x.x:8000` the mic will report
   "permission blocked".
3. Turn the laptop volume up and make sure the right microphone is selected
   (Chrome: `chrome://settings/content/microphone`).
4. Voice input in Chrome uses Google's online speech service, so the laptop needs internet. Read-aloud
   uses the **server voice** (Google, clear Hindi / Punjabi / Indian English via `POST /api/tts`) when
   there is internet, and falls back to the browser's own voices (Rishi, Lekha, Google हिन्दी) when not.
   Quick check before class: `python3 tts_server.py` should print `OK` for en, hi and pa.
5. Open the chat with the 🌾 button. Header should show: language picker, 🔊, ✕. The input row should
   show 🎤 and ➤.

## 0. Clear voice (server read-aloud)

**Natural (neural) voice setup, once:** `source .venv/bin/activate && pip install edge-tts`, then
restart the dashboard. `python3 tts_server.py` should now print `OK via edge (en-IN-NeerjaExpressiveNeural)`
for en and `OK via edge (hi-IN-SwaraNeural)` for hi; play the three `tts_check_*.mp3` files to listen.
Punjabi prints `via google` (the free Edge list has no Punjabi neural voice); to hear Punjabi in the natural
Hindi voice instead, set `TTS_VOICE_PA=hi-IN-SwaraNeural` in `.env` and compare. In DevTools → Network,
each `tts` response has an `X-TTS-Engine` header (`edge` or `google`).

- [ ] Open the chat, send "Where should I sell 10 quintal potato from Amritsar?".
- [ ] The reply is read in a **clear** Indian English voice (not the muffled Mac voice). In DevTools →
      Network you see `tts` requests returning `audio/mpeg`.
- [ ] Money is read as words: "₹1,163.80" is heard as "1163 rupees 80 paise", "₹1,23,456" as one
      number ("one lakh twenty three thousand…"). The bubble text is unchanged.
- [ ] Switch to हिन्दी and ਪੰਜਾਬੀ and ask again: both are read in a clear native voice. Punjabi is a real
      Punjabi voice, so the "no Punjabi voice" note does **not** appear.
- [ ] Compare with the old voice: in DevTools console run
      `localStorage.setItem('agribot_tts_engine','browser')`, replay a reply, then
      `localStorage.removeItem('agribot_tts_engine')` to go back.
- [ ] Fallback: turn Wi-Fi off and replay a reply. After a short pause (at most ~7 s) the browser voice
      reads it instead. With Wi-Fi back on, the server voice returns within 2 minutes.

## 1. English mic input

- [ ] Picker = **English**. Click 🎤.
- [ ] First time only: Chrome asks for microphone permission. Click **Allow**.
- [ ] The mic button turns red and pulses. The status line says "🎙️ Listening… tap the mic again to stop".
      The input placeholder says "Listening…".
- [ ] Say: *"Where should I sell ten quintal potato from Amritsar"*.
- [ ] Words appear in the input box **while you speak** (interim transcript).
- [ ] When you stop talking, the message is **sent automatically**, the mic stops pulsing and the status
      line clears.
- [ ] The reply appears and is **read aloud** in an Indian English voice, sentence by sentence, all the way
      to the end (including the "synthetic demo data" note). Prices are read as written in the bubble,
      for example "₹1,400 per quintal".

## 2. Hindi mic input

- [ ] Switch the picker to **हिन्दी**. The 🎤 tooltip now says "बोलकर पूछिए".
- [ ] Click 🎤 and say: *"अमृतसर से दस क्विंटल आलू कहाँ बेचूँ"*.
- [ ] The transcript appears in Devanagari while you speak and is auto-sent.
- [ ] The reply is in Hindi and is read aloud with a Hindi voice (for example "Google हिन्दी" or "Lekha").
      Units are read as "प्रति क्विंटल", "किलोमीटर".

## 3. Punjabi mic input

- [ ] Switch the picker to **ਪੰਜਾਬੀ**. Click 🎤 and say: *"ਅੰਮ੍ਰਿਤਸਰ ਤੋਂ ਦਸ ਕੁਇੰਟਲ ਆਲੂ ਕਿੱਥੇ ਵੇਚਾਂ"*.
- [ ] The transcript appears in Gurmukhi and is auto-sent.
- [ ] The reply is in Punjabi (Gurmukhi).
- [ ] If Chrome's Punjabi recognition hears nothing or gives the "Voice input stopped" message on this
      laptop, note it; typing in Punjabi still works and the read-aloud test below still applies.

## 4. Punjabi voice fallback (no internet / server voice off)

The server voice has real Punjabi. This fallback only happens without internet, or with
`TTS_SERVER=0` in `.env`, or with `agribot_tts_engine = 'browser'` set as in section 0. macOS and
Chrome normally have **no Punjabi voice** of their own.

- [ ] With the picker on **ਪੰਜਾਬੀ**, send any question (typed or spoken).
- [ ] A one-time note appears under the messages:
      "ℹ️ ਇਸ ਡਿਵਾਈਸ ਤੇ ਪੰਜਾਬੀ ਆਵਾਜ਼ ਨਹੀਂ ਹੈ, ਇਸ ਲਈ ਪੰਜਾਬੀ ਜਵਾਬ ਹਿੰਦੀ ਆਵਾਜ਼ ਵਿੱਚ ਪੜ੍ਹੇ ਜਾਣਗੇ।"
      It disappears after about 9 seconds.
- [ ] The Punjabi reply is read aloud **with a Hindi voice** and is understandable (the Gurmukhi text is
      converted to Devanagari before speaking; the numbers are the same).
- [ ] Send a second Punjabi question: the reply is read again, but the note does **not** appear again
      (it shows once per page load).
- [ ] Optional: in DevTools console run
      `speechSynthesis.getVoices().filter(v => v.lang.startsWith('pa'))`. If this lists a voice, the
      note should not appear and that voice is used instead.

## 5. Permission denied

- [ ] Click the 🔒/site-settings icon left of the address bar → Microphone → **Block**. Reload the page.
- [ ] Open the chat and click 🎤.
- [ ] A red message appears in the **current picker language**, for example English:
      "🎤 Microphone permission is blocked. Allow the mic from the browser address bar and try again."
- [ ] Repeat with the picker on हिन्दी and ਪੰਜਾਬੀ: the message is in Hindi / Punjabi.
- [ ] The mic button is back to normal (not pulsing) and typing still works.
- [ ] Set Microphone back to **Allow** and reload.

## 6. No speech / network errors

- [ ] Click 🎤 and stay silent for about 8 seconds. Message: "🎤 I did not hear anything. Tap the mic and
      speak again." (localized). Nothing is sent.
- [ ] Turn Wi-Fi off, click 🎤 and speak. Message: "🎤 Voice input needs internet. Check the connection or
      type your question." (localized). Turn Wi-Fi back on.

## 7. Tap again to stop

- [ ] Click 🎤, say a few words, then click 🎤 again before pausing.
- [ ] Listening stops. Chrome finalises what it heard and that text is sent. If nothing was heard yet,
      nothing is sent and any partial text stays in the box to edit.

## 8. Read-aloud toggle off

- [ ] Click 🔊 in the header. It changes to 🔇 and the tooltip says "Read replies aloud: OFF".
- [ ] Send a question: the reply appears but is **not** spoken.
- [ ] Reload the page and open the chat: the toggle is still 🔇 (saved in localStorage).
- [ ] Click 🔇 again → 🔊. The next reply is spoken.
- [ ] Turning the toggle off **while a reply is being read** stops the speech immediately.

## 9. Replay button

- [ ] Every bot message (including the welcome) has a small 🔊 button under it.
- [ ] Click it on an older reply: that reply is read again, and the button is highlighted green while
      speaking. Hovering it shows "Stop reading".
- [ ] Click the highlighted button again: speech stops.
- [ ] With the header toggle on 🔇, the replay button **still works** (it is an explicit request).
- [ ] Replay a Hindi reply while the picker is on English: it is read with the Hindi voice (the voice
      follows the language of the message text, not the picker).

## 10. Speech is cancelled at the right moments

- [ ] **Close the panel mid-speech:** start a long reply reading, click ✕ (or the 🌾/✕ floating button).
      Speech stops at once. Reopen: nothing resumes.
- [ ] **Mic starts mid-speech:** while a reply is being read, click 🎤. Speech stops and listening starts.
- [ ] **New message mid-speech:** while a reply is being read, type a new question and press Enter.
      The old reply stops; the new reply is read when it arrives.
- [ ] **Language change mid-speech:** switch the picker while a reply is being read. Speech stops.
- [ ] **Close the panel while waiting for a reply:** the reply is added but is not read aloud.

## 11. Existing behaviour still works

- [ ] Suggestion chips still send their question.
- [ ] Shift+Enter makes a new line, Enter sends, the "0 / 500" counter updates (also while dictating).
- [ ] With the chat **open**, the 60 s auto-refresh does not reload the page (conversation is kept).
- [ ] With the chat **closed**, the page reloads after 60 s and any speech stops.
- [ ] Sending more than 10 messages within a minute still shows the rate-limit reply (and it is read aloud).
- [ ] "📊 Based on: …" lines still appear under replies that used tools.

## 12. Unsupported browser

- [ ] Open http://localhost:8000 in **Firefox** (no speech recognition).
- [ ] The 🎤 button is hidden and one line under the messages says "🎤 Voice input needs Google Chrome.
      Use Chrome for voice." in the picker language.
- [ ] Typing and sending still work. Read-aloud still works if Firefox has voices.
- [ ] Safari: mic may work (it ships `webkitSpeechRecognition`); if not, the localized "Voice input stopped"
      message appears and typing still works.

## 13. Hands-free (phase 7)

- [ ] In Chrome, the 🗣️ button shows in the chat header (hidden in Firefox). Tap it: it turns red, a
      localized "Hands-free on" line appears and the mic starts listening.
- [ ] Ask "Where should I sell onion?" by voice. The bot asks for the quantity (buttons shown), reads the
      question aloud, and **after it finishes speaking** the mic starts again by itself. Say "10 quintal".
- [ ] Same for the mandi question; then the full answer is read and the mic starts again.
- [ ] With read-aloud 🔇 off, the mic restarts about half a second after each reply arrives.
- [ ] Stay silent twice in a row: hands-free switches itself off ("Hands-free off").
- [ ] Closing the chat panel, or tapping 🗣️ again, turns hands-free off and stops the mic.
- [ ] Blocked mic permission: the usual mic error shows and hands-free switches off (no loop).

## Notes

- Voice is purely in the browser. The server, `/api/chat` and `run_chat` are unchanged by phase 4.
- Read-aloud never changes numbers: it only removes markdown/emoji/links and expands unit abbreviations
  (`/qtl` → "per quintal", `किमी` → "किलोमीटर", `ਕਿ.ਮੀ.` → "ਕਿਲੋਮੀਟਰ"). The Gurmukhi → Devanagari
  conversion for the Hindi-voice fallback only touches Gurmukhi letters; digits stay as they are.
- Replies are spoken in sentence-sized chunks (at most about 160 characters each) because Chrome stops
  long utterances after about 15 seconds.
