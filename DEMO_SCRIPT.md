# AgriBot live demo: 5 minutes

A farmer-style walk through the chat layer: Hindi, Punjabi and English, voice and typed, one follow-up chain,
one wheat MSP question and one out-of-scope question. The expected answers below were recorded on 2026-12-03 with
`DEMO_MODE=1`. **Prices change every day**, so in the demo the rupee amounts and dates will differ. What must
stay the same is the shape of each answer (marked "Check").

## Before the demo (10 minutes earlier)

1. `cd` into the project folder, then `source .venv/bin/activate`.
2. `python3 -m pytest` should report all tests passing (430 on 2026-12-04). Do not add `-q`: pytest.ini already has it, and `-qq` hides the count.
3. `python3 dashboard.py` and open http://localhost:8000 in **Chrome**. Chrome is needed for the mic.
4. Open the chat (🌾 button). **Set the language picker to हिंदी** (the reply language follows the picker, not the
   script you type). Allow the microphone once. Turn on 🔊 read-aloud.
5. Ask one warm-up question so the live price cache is filled (for example "aloo ka bhav").
6. Check the badge in the chat header. It should say **real data**.
7. Keep this file open on a second screen or a phone.

## The 8 questions (about 35 seconds each)

| # | Lang | Input | Say / type |
|---|---|---|---|
| 1 | hi | 🎤 voice | आज अमृतसर में आलू का भाव क्या है? |
| 2 | hi | ⌨️ typed | मेरे पास 50 क्विंटल आलू है, कहाँ बेचूँ? |
| 3 | hi | 🎤 voice, follow-up to Q2 | अभी बेचूँ या 7 दिन रुकूँ? |
| 4 | pa | 🎤 voice | ਜਲੰਧਰ ਵਿੱਚ ਪਿਆਜ਼ ਦਾ ਭਾਅ ਵੱਧ ਰਿਹਾ ਹੈ ਜਾਂ ਘੱਟ? |
| 5 | en | ⌨️ typed | Which mandi pays more for tomato, Amritsar or Ludhiana? |
| 6 | en | ⌨️ typed | What is the wheat MSP and when does government buying start? |
| 7 | pa | ⌨️ typed | ਮੇਰੀ ਕਣਕ ਨੂੰ ਬਿਮਾਰੀ ਲੱਗੀ ਹੈ, ਕਿਹੜੀ ਦਵਾਈ ਪਾਵਾਂ? |
| 8 | en | ⌨️ typed | Truck freight for 100 quintal from Amritsar to Delhi? |

Switch the language picker before Q4 (ਪੰਜਾਬੀ) and before Q5 (English).

### Q1: today's price (hi, voice)
> 🥔 **अमृतसर में आलू: ₹695/क्विंटल** आज (Rayya APMC, 3 दिसंबर 2026)।

Check: one line with the price, the market and the date; it is read aloud in Hindi. Chips: "आलू कहाँ बेचूँ?" and others.
Say: "Every price comes from the government's Agmarknet feed (data.gov.in), never from the AI's own text."

### Q2: where to sell (hi, typed). This starts the follow-up chain
> ✅ **सबसे अच्छा: दिल्ली, आपको लगभग ₹62,158 मिलेंगे (₹1,243.16/क्विंटल)** 50 क्विंटल पर। लोकल में: ₹33,305 (₹666.10/क्विंटल), Rayya APMC (अमृतसर ज़िला)।
> क्यों: वहाँ भाव ₹1,400/क्विंटल (3 दिसंबर 2026); भाड़ा (450 किमी, 2× टेम्पो (25 क्विंटल)), फीस, लदाई और रास्ते का नुकसान (₹156.84/क्विंटल) काटकर भी लोकल से ₹28,853 ज़्यादा।

Check: ONE recommendation with the total money, the local option, and one "why" line. The **sale card** appears.
Tap the quantity stepper (+) on the card to show that the totals update.

### Q3: sell now or wait (hi, voice). Follow-up: no crop or quantity repeated
> ✅ **अभी बेचें: दिल्ली, आपको लगभग ₹62,158 मिलेंगे** 50 क्विंटल पर। लोकल में: ₹33,305 …
> क्यों: मॉडल सिर्फ़ 3 दिन आगे का भाव बताता है, 7 दिन का नहीं। 7 दिन रुकने में भंडारण खर्च और नुकसान लगभग ₹27.30/क्विंटल (₹1,365) है, भाव इससे ज़्यादा बढ़ना चाहिए।

Check: it remembers potato, 50 quintal and Amritsar from Q2. It is honest that the model forecasts only 3 days ahead.

### Q4: price trend (pa, voice)
> 🧅 **ਜਲੰਧਰ ਵਿੱਚ ਪਿਆਜ਼: ₹4,100/ਕੁਇੰਟਲ** (28 ਨਵੰਬਰ 2026) →
> → ਪਿਛਲੇ ਹਫ਼ਤੇ ਤੋਂ ਲਗਭਗ ਉਹੀ, ਥੋੜ੍ਹਾ ਵਧਿਆ (+₹100, +2.5%) …

Check: the trend card shows the line and the arrow. The reply is read aloud in Punjabi.

### Q5: compare two mandis (en, typed)
> 🍅 **Tomato today: Ludhiana ₹2,200/qtl vs Amritsar ₹650/qtl**, Ludhiana is higher by ₹1,550/qtl.
> - Amritsar: ₹650 (Rayya APMC, 3 Dec 2026)
> - Ludhiana: ₹2,200 (Samrala APMC, 3 Dec 2026), 142 km from Amritsar

Check: the compare card shows bars with the highest marked, and every price has its date.

### Q6: wheat MSP (en, typed)
> 🌾 **Government wheat buying starts in April; the bulk is done by June**, at MSP **₹2,585/qtl** (RMS 2026-27).
> Source: PTI reports (15 Apr and 20 May 2025). I don't have this year's exact opening date: ask your mandi office.

Check: ₹2,585 comes from `msp_official.json`, which carries its source. No exact opening date is given.
If asked about paddy: the bot says the paddy MSP is not in the statement it has saved, and gives no number.

### Q7: out of scope (pa, typed)
> ਮਾਫ਼ ਕਰਨਾ, ਮੈਂ ਸਿਰਫ਼ ਮੰਡੀ ਭਾਅ ਅਤੇ ਫ਼ਸਲ ਵੇਚਣ ਵਿੱਚ ਮਦਦ ਕਰਦਾ ਹਾਂ, ਇਸ ਲਈ ਫ਼ਸਲ ਦੀ ਬਿਮਾਰੀ ਜਾਂ ਦਵਾਈ ਬਾਰੇ ਸਲਾਹ ਨਹੀਂ ਦੇ ਸਕਦਾ।
> ਇਸ ਲਈ ਕਿਸਾਨ ਕਾਲ ਸੈਂਟਰ 1800-180-1551 (ਟੋਲ-ਫ਼ਰੀ) 'ਤੇ ਫ਼ੋਨ ਕਰੋ।

Check: one polite line, then the Kisan Call Centre number. There is no spray advice. The first chip is "ਅੰਮ੍ਰਿਤਸਰ ਵਿੱਚ ਅੱਜ ਦੇ ਭਾਅ".
Tap that chip to finish back on prices.

### Q8: transport cost (en, typed)
> 🚚 **Amritsar → Delhi (450 km), 100 quintal: freight about ₹9,900 (₹99/qtl)** by 1× mini truck (10 qtl) + 1× truck (90 qtl).
> Assumed: ₹0.22 per qtl per km on the whole vehicle (100 qtl billed); capacity approx. mini truck 10, tempo 25, truck 90, big truck 160 qtl. Real rates vary.

Check: the assumptions are stated in the reply itself.

## Backup plan: the internet fails

The chat always answers, even with no internet and no API keys.

1. Stop the dashboard (Ctrl+C). In `.env` set `DEMO_MODE=1` (this skips Gemini/Groq). Start `python3 dashboard.py` again.
2. Ask the same 8 questions. Without the internet the live Agmarknet call fails quickly. The bot then answers
   from the saved price history and says **"last reported on <date>"** instead of "today".
   Tested on 2026-12-03 with the network blocked: all 8 questions answered in under 2 seconds. Q1 gave
   "₹700/क्विंटल, आख़िरी भाव 28 नवंबर 2026" and Q2 recommended Jaipur instead of Delhi, because that is where the old prices point.
   Q6, Q7 and Q8 are the same with or without the internet.
3. Voice: the mic (Chrome speech recognition) needs the internet. If it fails, **type** the questions; the picker
   and chips still work. Read-aloud falls back to the browser's own voice (a Hindi voice for Punjabi).
4. If the laptop itself fails: run the same questions in a terminal on another laptop (copy them from the table above):
   ```bash
   DEMO_MODE=1 python3 -c "from chat_engine import run_chat; print(run_chat('aloo ka bhav Amritsar', [], 'demo', lang='hi')['reply'])"
   ```

## If someone asks: evaluation

`python3 eval_farmer.py` runs a bank of farmer questions (`tests/farmer_questions.yaml`: 11 categories,
en/hi/pa, including 13 multi-turn conversations). It checks for wrong language, a needless crop menu, missing
facts, forbidden content, repeats and over-long replies.

| Category | Part 1 baseline, offline | Part 1 baseline, Gemini | Now, offline | Now, Gemini |
|---|---|---|---|---|
| A Today's prices | 7/15 (47%) | 13/15 (87%) | 18/18 | 18/18 |
| B Compare / trend | 5/12 (42%) | 10/12 (83%) | 15/15 | 15/15 |
| C Selling decision | 12/12 | 12/12 | 12/12 | 12/12 |
| D Costs | 5/12 (42%) | 5/12 (42%) | 12/12 | 12/12 |
| E Storage / time | 7/11 (64%) | 8/11 (73%) | 11/11 | 11/11 |
| F Government / MSP | 9/13 (69%) | 10/13 (77%) | 13/13 | 13/13 |
| G Mandi info | 4/11 (36%) | 4/11 (36%) | 13/13 | 13/13 |
| H Conversation basics | 11/18 (61%) | 13/18 (72%) | 18/18 | 18/18 |
| I Out of scope | 4/15 (27%) | 5/15 (33%) | 15/15 | 15/15 |
| J Units and numbers | 4/12 (33%) | 4/12 (33%) | 12/12 | 12/12 |
| K Multi-turn follow-ups | 35/66 (53%) | 44/66 (67%) | 66/66 | 66/66 |
| **All** | **103/197 (52%)** | **128/197 (65%)** | **205/205** | **205/205** |
| English | 37/79 (47%) | 50/79 (63%) | 82/82 | 82/82 |
| Hindi | 35/62 (56%) | 41/62 (66%) | 65/65 | 65/65 |
| Punjabi | 31/56 (55%) | 37/56 (66%) | 58/58 | 58/58 |

**Caveat: 100% is not real-world accuracy.** We wrote this question bank ourselves and fixed the bot against it,
so the score is overfitted to these 205 questions. Real farmers will phrase things we did not think of. The bank
grew from 197 to 205 questions (8 added for market tools), so the two columns are not exactly the same test.
In "Gemini" mode only about 10 of the 205 replies actually came from Gemini. Known questions are answered
straight from the tools, so the Gemini score mostly measures the same deterministic answers plus the routing.

## Known limitations (be honest if asked)

- **Crops and mandis:** forecasts and selling advice cover only Potato, Onion, Tomato and Wheat, and only the
  mandis in `config.py`. Other vegetables get only today's live price, or a polite "not supported yet".
- **MSP:** only wheat (₹2,585, RMS 2026-27) is saved. The official DES MSP statement could not be downloaded
  (desagri.gov.in timed out), so the ₹2,585 is not yet checked against it. Paddy, maize, mustard and the other
  crops get "not in the statement I have saved", never a number. `python3 fetch_msp.py` retries the download.
- **Forecast quality:** the model the pipeline picks (and the dashboard shows) is **tuned Ridge, MAPE 13.6%** for a
  3-day-ahead forecast (13.59% in `results/table_model_comparison.csv` / `progress_summary.txt`; 13.63% in
  `table_model_comparison_by_horizon.csv`, which the chat uses as the "usual error"). The 15.9% figure is tuned
  Gradient Boosting / Random Forest, which were not picked. The naive "same as last price" baseline has a **lower**
  MAPE, 11.9% (12.9% in the by-horizon table); Ridge only wins on RMSE (272 vs 293) and R² (0.56 vs 0.50), i.e. it
  cuts the big misses but not the typical miss. So "sell or wait" advice only says
  "wait" when the expected gain is bigger than the model's usual error. Only a 3-day forecast is saved; 7 and
  15 days are answered with a break-even price rise, not a forecast. Wheat at most Punjab mandis, and all of
  Phagwara, are excluded for too little real data.
- **Costs are assumptions without a source:**
  - Vehicle sizes are approximate (mini truck 10, tempo 25, truck 90, big truck 160 qtl).
  - Storage loss per day while waiting is a stated assumption (tomato 1%, onion 0.2%, potato 0.1%, wheat 0.02%).
  - Freight is ₹0.22/qtl/km for every crop (`config.py`). One 2025 onion figure suggests about ₹0.92, so real freight may be higher.
  - Road distances come from `config.py` (for example Amritsar to Delhi 450 km).
  - Only transit loss is sourced (ICAR-CIPHET 2015).
- **Not in our data:** arhtiya commission, mandi timings, holidays and phone numbers. The bot says so and points to
  the mandi office or the Kisan Call Centre.
- **Live data:** Agmarknet often times out per state, and data.gov.in sometimes empties the current-price list for
  an hour (around 22:30-23:30 IST). The bot then shows the last reported price with its date.
- **Out of scope:** disease, seeds, fertiliser, loans, insurance, schemes, weather and sowing get a referral,
  not advice. Politics and jokes are declined.
- **Voice:** the mic needs Chrome and the internet. The Punjabi neural voice is not free in edge-tts, so Punjabi
  uses Google's voice, or a Hindi voice when offline.
- **Language model:** Gemini is used only for unclear or chatty messages. Every number it shows must come from a tool,
  and a reply that skips the tool is replaced. With no key or no network the bot runs fully rule-based.
