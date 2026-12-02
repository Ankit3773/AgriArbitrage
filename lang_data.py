"""
lang_data.py
============
All language data for the AgriBot chat layer, in one place:

  * synonym maps: words a farmer may type (English, Hinglish, Devanagari,
    Gurmukhi) -> canonical config.py crop / mandi names
  * words for crops / places we have NO data for (rule 9)
  * local display names of crops and mandis in Hindi and Punjabi
  * chat UI strings (header, welcome, placeholder, suggestion chips, ...)
  * offline-mode reply templates

Languages: "en" English, "hi" Hindi (Devanagari), "pa" Punjabi (Gurmukhi).
Pure data plus two tiny helpers (t(), translate_advice()); no imports from the
pipeline, so it can never break the chat.

Templates never contain numbers of their own: every number is filled in by the
caller from a tool result. {u} (per-quintal unit) and {km_u} (kilometre unit)
are filled in automatically by t().
"""

import re

LANGS = ("en", "hi", "pa")
DEFAULT_LANG = "en"

# ── Synonyms (canonical config.py name -> words a farmer may type) ───────────
CROP_SYNONYMS = {
    "Potato": ["potato", "potatoes", "aloo", "aaloo", "alu", "aalu", "batata", "आलू", "ਆਲੂ"],
    "Onion":  ["onion", "onions", "pyaz", "pyaaz", "piaz", "pyaj", "pyaaj", "piyaz", "piyaj", "kanda",
               "प्याज", "प्याज़", "ਪਿਆਜ਼", "ਪਿਆਜ", "ਗੰਢੇ"],
    "Tomato": ["tomato", "tomatoes", "tamatar", "tamater", "timatar", "टमाटर", "ਟਮਾਟਰ"],
    "Wheat":  ["wheat", "gehu", "gehun", "gehoon", "gahu", "kanak", "गेहूं", "गेहूँ", "गेंहू",
               "गेहूॅं", "ਕਣਕ"],
}
MANDI_SYNONYMS = {
    "Amritsar":   ["amritsar", "ambarsar", "अमृतसर", "ਅੰਮ੍ਰਿਤਸਰ", "ਅੰਬਰਸਰ"],
    "Jalandhar":  ["jalandhar", "jalandar", "jullundur", "jalander", "जालंधर", "जलंधर", "ਜਲੰਧਰ"],
    "Ludhiana":   ["ludhiana", "ludhiyana", "लुधियाना", "ਲੁਧਿਆਣਾ"],
    "Phagwara":   ["phagwara", "phagwada", "फगवाड़ा", "फगवाड़ा", "फगवाडा", "ਫਗਵਾੜਾ"],
    "Delhi":      ["delhi", "dilli", "new delhi", "azadpur", "दिल्ली", "ਦਿੱਲੀ", "ਦਿਲੀ"],
    "Chandigarh": ["chandigarh", "chandigad", "चंडीगढ़", "चंडीगढ", "ਚੰਡੀਗੜ੍ਹ", "ਚੰਡੀਗੜ"],
    "Jaipur":     ["jaipur", "जयपुर", "ਜੈਪੁਰ"],
}

# Words that name crops / places we have NO data for (rule 9).
UNSUPPORTED_CROP_WORDS = {
    "rice": "Rice", "paddy": "Rice", "chawal": "Rice", "basmati": "Rice", "dhan": "Rice",
    "चावल": "चावल", "धान": "धान", "ਚੌਲ": "ਚੌਲ", "ਝੋਨਾ": "ਝੋਨਾ", "ਝੋਨੇ": "ਝੋਨਾ",
    "garlic": "Garlic", "lahsun": "Garlic", "lehsun": "Garlic", "लहसुन": "लहसुन", "ਲਸਣ": "ਲਸਣ",
    "maize": "Maize", "corn": "Maize", "makka": "Maize", "makki": "Maize", "मक्का": "मक्का", "ਮੱਕੀ": "ਮੱਕੀ",
    "cotton": "Cotton", "kapas": "Cotton", "narma": "Cotton", "कपास": "कपास", "ਕਪਾਹ": "ਕਪਾਹ", "ਨਰਮਾ": "ਨਰਮਾ",
    "sugarcane": "Sugarcane", "ganna": "Sugarcane", "गन्ना": "गन्ना", "ਗੰਨਾ": "ਗੰਨਾ",
    "mustard": "Mustard", "sarson": "Mustard", "सरसों": "सरसों", "ਸਰ੍ਹੋਂ": "ਸਰ੍ਹੋਂ",
    "soybean": "Soybean", "soyabean": "Soybean", "bajra": "Bajra", "jowar": "Jowar",
    "barley": "Barley", "jau": "Barley", "gram": "Gram", "chana": "Gram", "चना": "चना",
    "cauliflower": "Cauliflower", "gobhi": "Cauliflower", "cabbage": "Cabbage", "गोभी": "गोभी",
    "brinjal": "Brinjal", "baingan": "Brinjal", "peas": "Peas", "matar": "Peas",
    "carrot": "Carrot", "gajar": "Carrot", "ginger": "Ginger", "adrak": "Ginger",
    "chilli": "Chilli", "chili": "Chilli", "mirch": "Chilli", "banana": "Banana",
    "apple": "Apple", "mango": "Mango", "capsicum": "Capsicum", "okra": "Okra", "bhindi": "Okra",
    "kinnow": "Kinnow", "moong": "Moong", "masoor": "Masoor",
    "भिंडी": "भिंडी", "ਭਿੰਡੀ": "ਭਿੰਡੀ", "मटर": "मटर", "ਮਟਰ": "ਮਟਰ", "गाजर": "गाजर", "ਗਾਜਰ": "ਗਾਜਰ",
    "मिर्च": "मिर्च", "ਮਿਰਚ": "ਮਿਰਚ", "अदरक": "अदरक", "बैंगन": "बैंगन", "ਬੈਂਗਣ": "ਬੈਂਗਣ",
    "सोयाबीन": "सोयाबीन", "बाजरा": "बाजरा", "ਬਾਜਰਾ": "ਬਾਜਰਾ", "ਗੋਭੀ": "ਗੋਭੀ", "ਕਿੰਨੂ": "ਕਿੰਨੂ",
}
UNSUPPORTED_PLACE_WORDS = {
    "mumbai": "Mumbai", "bombay": "Mumbai", "vashi": "Mumbai", "मुंबई": "मुंबई", "ਮੁੰਬਈ": "ਮੁੰਬਈ",
    "ahmedabad": "Ahmedabad", "अहमदाबाद": "अहमदाबाद",
    "lucknow": "Lucknow", "लखनऊ": "लखनऊ",
    "bangalore": "Bangalore", "bengaluru": "Bangalore", "बेंगलुरु": "बेंगलुरु", "बैंगलोर": "बैंगलोर",
    "pune": "Pune", "पुणे": "पुणे", "kolkata": "Kolkata", "calcutta": "Kolkata", "कोलकाता": "कोलकाता",
    "chennai": "Chennai", "hyderabad": "Hyderabad", "nashik": "Nashik", "lasalgaon": "Lasalgaon",
    "indore": "Indore", "bhopal": "Bhopal", "patna": "Patna", "surat": "Surat", "nagpur": "Nagpur",
    "kanpur": "Kanpur", "agra": "Agra", "varanasi": "Varanasi", "patiala": "Patiala",
    "ਪਟਿਆਲਾ": "ਪਟਿਆਲਾ", "पटियाला": "पटियाला", "bathinda": "Bathinda", "ਬਠਿੰਡਾ": "ਬਠਿੰਡਾ",
    "mohali": "Mohali", "karnal": "Karnal", "panipat": "Panipat", "ambala": "Ambala",
    "sonipat": "Sonipat", "moga": "Moga", "hoshiarpur": "Hoshiarpur", "gurdaspur": "Gurdaspur",
    "pathankot": "Pathankot", "firozpur": "Firozpur", "ferozepur": "Firozpur", "sangrur": "Sangrur",
}

# Localised display names for replies.
LOCAL_NAMES = {
    "hi": {
        "Potato": "आलू", "Onion": "प्याज", "Tomato": "टमाटर", "Wheat": "गेहूं",
        "Amritsar": "अमृतसर", "Jalandhar": "जालंधर", "Ludhiana": "लुधियाना", "Phagwara": "फगवाड़ा",
        "Delhi": "दिल्ली", "Chandigarh": "चंडीगढ़", "Jaipur": "जयपुर",
    },
    "pa": {
        "Potato": "ਆਲੂ", "Onion": "ਪਿਆਜ਼", "Tomato": "ਟਮਾਟਰ", "Wheat": "ਕਣਕ",
        "Amritsar": "ਅੰਮ੍ਰਿਤਸਰ", "Jalandhar": "ਜਲੰਧਰ", "Ludhiana": "ਲੁਧਿਆਣਾ", "Phagwara": "ਫਗਵਾੜਾ",
        "Delhi": "ਦਿੱਲੀ", "Chandigarh": "ਚੰਡੀਗੜ੍ਹ", "Jaipur": "ਜੈਪੁਰ",
    },
}

LANG_NAMES = {
    "en": "English",
    "hi": "Hindi (Devanagari script)",
    "pa": "Punjabi (Gurmukhi script)",
}

# ── Read-aloud: unit words to expand before speaking (numbers are never touched) ─
# Longest first. Applied to every reply in the browser before speechSynthesis.
TTS_REPLACE = [
    ["/qtl", " per quintal"], ["qtl", "quintal"],
    ["/क्विंटल", " प्रति क्विंटल"], ["किमी", "किलोमीटर"],
    ["/ਕੁਇੰਟਲ", " ਪ੍ਰਤੀ ਕੁਇੰਟਲ"], ["ਕਿ.ਮੀ.", "ਕਿਲੋਮੀਟਰ"],
]

# ── Chat UI strings (served to the browser as /chat_i18n.js) ────────────────
UI_STRINGS = {
    "en": {
        "lang_name": "English",
        "lang_label": "Language",
        "title": "🤖 AgriBot Assistant",
        "subtitle": "Ask about prices, profits & where to sell",
        "welcome": ("👋 Namaste! I am AgriBot.\n\nAsk me where to sell your crop, check a profit "
                    "calculation, or see forecast prices.\n\nAll my numbers come directly from your "
                    "ML models. I never make them up."),
        "placeholder": "Ask about crops, prices, profits…",
        "suggestions": [
            "Where should I sell 10 quintal potato from Amritsar?",
            "I bought tomato at 1800. Profit if I sell in Delhi at 2200?",
            "How reliable are your predictions?",
        ],
        "based_on": "📊 Based on: ",
        "no_response": "Sorry, I could not get a response.",
        "network_error": "⚠️ Network error. Please check the server is running.",
        "fab_title": "Ask AgriBot",
        "send_title": "Send",
        "close_title": "Close",
        # Voice (phase 4)
        "mic_title": "Speak your question",
        "mic_stop_title": "Stop listening",
        "listening": "🎙️ Listening… tap the mic again to stop",
        "listening_placeholder": "Listening…",
        "voice_unsupported": "🎤 Voice input needs Google Chrome. Use Chrome for voice.",
        "err_mic_denied": "🎤 Microphone permission is blocked. Allow the mic from the browser address bar and try again.",
        "err_no_mic": "🎤 No microphone found. Please connect a mic and try again.",
        "err_no_speech": "🎤 I did not hear anything. Tap the mic and speak again.",
        "err_voice_network": "🎤 Voice input needs internet. Check the connection or type your question.",
        "err_voice_generic": "🎤 Voice input stopped. Please try again or type your question.",
        "tts_on_title": "Read replies aloud: ON (tap to turn off)",
        "tts_off_title": "Read replies aloud: OFF (tap to turn on)",
        "replay_title": "Read this reply aloud",
        "stop_speaking_title": "Stop reading",
        "pa_voice_note": "ℹ️ No Punjabi voice on this device, so Punjabi replies are read with a Hindi voice.",
        "tts_replace": TTS_REPLACE,
        "tts_rupee": "rupees", "tts_paise": "paise", "tts_minus": "minus",
        # Cards + farmer mode (phase 5). Labels only: every number comes from the card JSON.
        "card": {
            "for_qty": "{q} quintal", "from": "from {origin}",
            "best_mandi": "Best mandi", "net_per_qtl": "Net profit / quintal",
            "net_loss_per_qtl": "Net loss / quintal",
            "total": "Total for {q} quintal", "total_loss": "Total loss for {q} quintal",
            "sell_price": "Expected price", "distance": "Distance", "days": "Days",
            "best_day": "Best day to sell", "compare": "Top 3 mandis (net profit / quintal)",
            "local": "Price in {mandi} now", "local_fc": "forecast {amt}",
            "your_pick": "You asked about {mandi}",
            "badge_demo": "Demo data", "badge_real": "Real Agmarknet data",
            "badge_live": "Live Agmarknet · {date}", "live_price": "Today's price", "range": "range", "no_price": "No price today", "not_reached": "Agmarknet did not respond", "prediction": "Prediction (demo data)", "prediction_real": "Prediction (model)", "net_today": "You get / quintal", "total_today": "In hand for {q} quintal", "compare_live": "Top 3 today (you get / quintal)",
            "suno": "🔊 Suno", "suno_title": "Hear a short summary",
            "km": "km", "per_q": "/qtl", "best_tag": "BEST", "asked_tag": "ASKED",
        },
        "farmer_btn": "👨‍🌾 Farmer mode", "farmer_title": "Quick advice: pick crop, quantity, mandi",
        "form_crop": "Crop", "form_qty": "Quantity (quintal)", "form_origin": "Your mandi",
        "form_go": "Show best mandi", "form_cancel": "Cancel",
        "form_query": "Where should I sell {q} quintal {crop} from {origin}?",
        "chip_and_in": "And in {mandi}?", "chip_when": "When should I sell?",
        "chip_accuracy": "How accurate is this?",
        "tools": {
            "get_recommendations": "mandi recommendations",
            "calculate_profit": "profit calculator",
            "get_price_forecast": "price forecast",
            "get_model_info": "model accuracy",
            "get_live_price": "today's Agmarknet price",
            "get_live_sell_options": "today's Agmarknet sell options",
            "get_nearest_mandi_options": "nearest mandis with data",
        },
    },
    "hi": {
        "lang_name": "हिन्दी",
        "lang_label": "भाषा",
        "title": "🤖 एग्रीबॉट सहायक",
        "subtitle": "भाव, मुनाफ़ा और फसल कहाँ बेचें, पूछिए",
        "welcome": ("👋 नमस्ते! मैं एग्रीबॉट हूँ।\n\nमुझसे पूछिए कि फसल कहाँ बेचें, मुनाफ़ा कितना होगा, "
                    "या मंडी का अनुमानित भाव क्या है।\n\nमेरे सारे आंकड़े सीधे आपके ML मॉडल से आते हैं। "
                    "मैं कोई आंकड़ा खुद से नहीं बनाता।"),
        "placeholder": "फसल, भाव, मुनाफ़े के बारे में पूछिए…",
        "suggestions": [
            "अमृतसर से 10 क्विंटल आलू कहाँ बेचूँ?",
            "1800 में खरीदा टमाटर दिल्ली में 2200 पर बेचूँ तो मुनाफ़ा कितना?",
            "आपके अनुमान कितने सटीक हैं?",
        ],
        "based_on": "📊 आधार: ",
        "no_response": "माफ़ कीजिए, जवाब नहीं मिल पाया।",
        "network_error": "⚠️ नेटवर्क में दिक्कत है। कृपया देखें कि सर्वर चल रहा है।",
        "fab_title": "एग्रीबॉट से पूछें",
        "send_title": "भेजें",
        "close_title": "बंद करें",
        # Voice (phase 4)
        "mic_title": "बोलकर पूछिए",
        "mic_stop_title": "सुनना बंद करें",
        "listening": "🎙️ सुन रहा हूँ… रोकने के लिए माइक दोबारा दबाएँ",
        "listening_placeholder": "सुन रहा हूँ…",
        "voice_unsupported": "🎤 बोलकर पूछने के लिए Google Chrome इस्तेमाल करें।",
        "err_mic_denied": "🎤 माइक की अनुमति नहीं मिली। ब्राउज़र के एड्रेस बार से माइक की अनुमति दें और फिर कोशिश करें।",
        "err_no_mic": "🎤 कोई माइक नहीं मिला। माइक लगाकर फिर कोशिश करें।",
        "err_no_speech": "🎤 कुछ सुनाई नहीं दिया। माइक दबाकर फिर से बोलिए।",
        "err_voice_network": "🎤 बोलकर पूछने के लिए इंटरनेट चाहिए। कनेक्शन देखें या सवाल टाइप करें।",
        "err_voice_generic": "🎤 आवाज़ पहचान रुक गई। फिर कोशिश करें या सवाल टाइप करें।",
        "tts_on_title": "जवाब पढ़कर सुनाना: चालू (बंद करने के लिए दबाएँ)",
        "tts_off_title": "जवाब पढ़कर सुनाना: बंद (चालू करने के लिए दबाएँ)",
        "replay_title": "यह जवाब फिर से सुनें",
        "stop_speaking_title": "पढ़ना बंद करें",
        "pa_voice_note": "ℹ️ इस डिवाइस पर पंजाबी आवाज़ नहीं है, इसलिए पंजाबी जवाब हिंदी आवाज़ में पढ़े जाएंगे।",
        "tts_replace": TTS_REPLACE,
        "tts_rupee": "रुपये", "tts_paise": "पैसे", "tts_minus": "माइनस",
        "card": {
            "for_qty": "{q} क्विंटल", "from": "{origin} से",
            "best_mandi": "सबसे अच्छी मंडी", "net_per_qtl": "शुद्ध मुनाफ़ा / क्विंटल",
            "net_loss_per_qtl": "शुद्ध घाटा / क्विंटल",
            "total": "{q} क्विंटल पर कुल", "total_loss": "{q} क्विंटल पर कुल घाटा",
            "sell_price": "अनुमानित भाव", "distance": "दूरी", "days": "दिन",
            "best_day": "बेचने का सही दिन", "compare": "टॉप 3 मंडियाँ (शुद्ध मुनाफ़ा / क्विंटल)",
            "local": "{mandi} में अभी भाव", "local_fc": "अनुमान {amt}",
            "your_pick": "आपने {mandi} के बारे में पूछा",
            "badge_demo": "डेमो डेटा", "badge_real": "असली एगमार्कनेट डेटा",
            "badge_live": "लाइव एगमार्कनेट · {date}", "live_price": "आज का भाव", "range": "दायरा", "no_price": "आज कोई भाव नहीं", "not_reached": "एगमार्कनेट से जवाब नहीं", "prediction": "अनुमान (डेमो डेटा)", "prediction_real": "अनुमान (मॉडल)", "net_today": "आपको मिलेगा / क्विंटल", "total_today": "{q} क्विंटल पर हाथ में", "compare_live": "आज के टॉप 3 (आपको / क्विंटल)",
            "suno": "🔊 सुनो", "suno_title": "छोटा सार सुनें",
            "km": "किमी", "per_q": "/क्विंटल", "best_tag": "सबसे अच्छी", "asked_tag": "पूछी",
        },
        "farmer_btn": "👨‍🌾 किसान मोड", "farmer_title": "जल्दी सलाह: फसल, मात्रा, मंडी चुनें",
        "form_crop": "फसल", "form_qty": "मात्रा (क्विंटल)", "form_origin": "आपकी मंडी",
        "form_go": "सबसे अच्छी मंडी दिखाओ", "form_cancel": "रद्द करें",
        "form_query": "{origin} से {q} क्विंटल {crop} कहाँ बेचूँ?",
        "chip_and_in": "और {mandi} में?", "chip_when": "कब बेचूँ?",
        "chip_accuracy": "यह कितना सटीक है?",
        "tools": {
            "get_recommendations": "मंडी सुझाव",
            "calculate_profit": "मुनाफ़े का हिसाब",
            "get_price_forecast": "भाव का अनुमान",
            "get_model_info": "मॉडल की सटीकता",
            "get_live_price": "एगमार्कनेट आज का भाव",
            "get_live_sell_options": "एगमार्कनेट आज कहाँ बेचें",
            "get_nearest_mandi_options": "डेटा वाली नज़दीकी मंडियाँ",
        },
    },
    "pa": {
        "lang_name": "ਪੰਜਾਬੀ",
        "lang_label": "ਭਾਸ਼ਾ",
        "title": "🤖 ਐਗਰੀਬੋਟ ਸਹਾਇਕ",
        "subtitle": "ਭਾਅ, ਮੁਨਾਫ਼ਾ ਅਤੇ ਫ਼ਸਲ ਕਿੱਥੇ ਵੇਚਣੀ ਹੈ, ਪੁੱਛੋ",
        "welcome": ("👋 ਸਤਿ ਸ੍ਰੀ ਅਕਾਲ! ਮੈਂ ਐਗਰੀਬੋਟ ਹਾਂ।\n\nਮੈਨੂੰ ਪੁੱਛੋ ਕਿ ਫ਼ਸਲ ਕਿੱਥੇ ਵੇਚਣੀ ਹੈ, ਮੁਨਾਫ਼ਾ ਕਿੰਨਾ "
                    "ਹੋਵੇਗਾ, ਜਾਂ ਮੰਡੀ ਦਾ ਅੰਦਾਜ਼ਨ ਭਾਅ ਕੀ ਹੈ।\n\nਮੇਰੇ ਸਾਰੇ ਅੰਕੜੇ ਸਿੱਧੇ ਤੁਹਾਡੇ ML ਮਾਡਲ ਤੋਂ ਆਉਂਦੇ ਹਨ। "
                    "ਮੈਂ ਕੋਈ ਅੰਕੜਾ ਆਪਣੇ ਕੋਲੋਂ ਨਹੀਂ ਬਣਾਉਂਦਾ।"),
        "placeholder": "ਫ਼ਸਲ, ਭਾਅ, ਮੁਨਾਫ਼ੇ ਬਾਰੇ ਪੁੱਛੋ…",
        "suggestions": [
            "ਅੰਮ੍ਰਿਤਸਰ ਤੋਂ 10 ਕੁਇੰਟਲ ਆਲੂ ਕਿੱਥੇ ਵੇਚਾਂ?",
            "1800 ਵਿੱਚ ਖ਼ਰੀਦਿਆ ਟਮਾਟਰ ਦਿੱਲੀ ਵਿੱਚ 2200 ਤੇ ਵੇਚਾਂ ਤਾਂ ਮੁਨਾਫ਼ਾ ਕਿੰਨਾ?",
            "ਤੁਹਾਡੇ ਅੰਦਾਜ਼ੇ ਕਿੰਨੇ ਸਹੀ ਹਨ?",
        ],
        "based_on": "📊 ਆਧਾਰ: ",
        "no_response": "ਮਾਫ਼ ਕਰਨਾ, ਜਵਾਬ ਨਹੀਂ ਮਿਲ ਸਕਿਆ।",
        "network_error": "⚠️ ਨੈੱਟਵਰਕ ਵਿੱਚ ਦਿੱਕਤ ਹੈ। ਕਿਰਪਾ ਕਰਕੇ ਵੇਖੋ ਕਿ ਸਰਵਰ ਚੱਲ ਰਿਹਾ ਹੈ।",
        "fab_title": "ਐਗਰੀਬੋਟ ਨੂੰ ਪੁੱਛੋ",
        "send_title": "ਭੇਜੋ",
        "close_title": "ਬੰਦ ਕਰੋ",
        # Voice (phase 4)
        "mic_title": "ਬੋਲ ਕੇ ਪੁੱਛੋ",
        "mic_stop_title": "ਸੁਣਨਾ ਬੰਦ ਕਰੋ",
        "listening": "🎙️ ਸੁਣ ਰਿਹਾ ਹਾਂ… ਰੋਕਣ ਲਈ ਮਾਈਕ ਦੁਬਾਰਾ ਦਬਾਓ",
        "listening_placeholder": "ਸੁਣ ਰਿਹਾ ਹਾਂ…",
        "voice_unsupported": "🎤 ਬੋਲ ਕੇ ਪੁੱਛਣ ਲਈ Google Chrome ਵਰਤੋ।",
        "err_mic_denied": "🎤 ਮਾਈਕ ਦੀ ਇਜਾਜ਼ਤ ਨਹੀਂ ਮਿਲੀ। ਬ੍ਰਾਊਜ਼ਰ ਦੀ ਐਡਰੈੱਸ ਬਾਰ ਤੋਂ ਮਾਈਕ ਦੀ ਇਜਾਜ਼ਤ ਦਿਓ ਅਤੇ ਫਿਰ ਕੋਸ਼ਿਸ਼ ਕਰੋ।",
        "err_no_mic": "🎤 ਕੋਈ ਮਾਈਕ ਨਹੀਂ ਮਿਲਿਆ। ਮਾਈਕ ਲਗਾ ਕੇ ਫਿਰ ਕੋਸ਼ਿਸ਼ ਕਰੋ।",
        "err_no_speech": "🎤 ਕੁਝ ਸੁਣਾਈ ਨਹੀਂ ਦਿੱਤਾ। ਮਾਈਕ ਦਬਾ ਕੇ ਫਿਰ ਬੋਲੋ।",
        "err_voice_network": "🎤 ਬੋਲ ਕੇ ਪੁੱਛਣ ਲਈ ਇੰਟਰਨੈੱਟ ਚਾਹੀਦਾ ਹੈ। ਕੁਨੈਕਸ਼ਨ ਵੇਖੋ ਜਾਂ ਸਵਾਲ ਟਾਈਪ ਕਰੋ।",
        "err_voice_generic": "🎤 ਆਵਾਜ਼ ਪਛਾਣ ਰੁਕ ਗਈ। ਫਿਰ ਕੋਸ਼ਿਸ਼ ਕਰੋ ਜਾਂ ਸਵਾਲ ਟਾਈਪ ਕਰੋ।",
        "tts_on_title": "ਜਵਾਬ ਪੜ੍ਹ ਕੇ ਸੁਣਾਉਣਾ: ਚਾਲੂ (ਬੰਦ ਕਰਨ ਲਈ ਦਬਾਓ)",
        "tts_off_title": "ਜਵਾਬ ਪੜ੍ਹ ਕੇ ਸੁਣਾਉਣਾ: ਬੰਦ (ਚਾਲੂ ਕਰਨ ਲਈ ਦਬਾਓ)",
        "replay_title": "ਇਹ ਜਵਾਬ ਫਿਰ ਸੁਣੋ",
        "stop_speaking_title": "ਪੜ੍ਹਨਾ ਬੰਦ ਕਰੋ",
        "pa_voice_note": "ℹ️ ਇਸ ਡਿਵਾਈਸ ਤੇ ਪੰਜਾਬੀ ਆਵਾਜ਼ ਨਹੀਂ ਹੈ, ਇਸ ਲਈ ਪੰਜਾਬੀ ਜਵਾਬ ਹਿੰਦੀ ਆਵਾਜ਼ ਵਿੱਚ ਪੜ੍ਹੇ ਜਾਣਗੇ।",
        "tts_replace": TTS_REPLACE,
        "tts_rupee": "ਰੁਪਏ", "tts_paise": "ਪੈਸੇ", "tts_minus": "ਮਾਇਨਸ",
        "card": {
            "for_qty": "{q} ਕੁਇੰਟਲ", "from": "{origin} ਤੋਂ",
            "best_mandi": "ਸਭ ਤੋਂ ਵਧੀਆ ਮੰਡੀ", "net_per_qtl": "ਸ਼ੁੱਧ ਮੁਨਾਫ਼ਾ / ਕੁਇੰਟਲ",
            "net_loss_per_qtl": "ਸ਼ੁੱਧ ਘਾਟਾ / ਕੁਇੰਟਲ",
            "total": "{q} ਕੁਇੰਟਲ ਤੇ ਕੁੱਲ", "total_loss": "{q} ਕੁਇੰਟਲ ਤੇ ਕੁੱਲ ਘਾਟਾ",
            "sell_price": "ਅੰਦਾਜ਼ਨ ਭਾਅ", "distance": "ਦੂਰੀ", "days": "ਦਿਨ",
            "best_day": "ਵੇਚਣ ਦਾ ਸਹੀ ਦਿਨ", "compare": "ਟੌਪ 3 ਮੰਡੀਆਂ (ਸ਼ੁੱਧ ਮੁਨਾਫ਼ਾ / ਕੁਇੰਟਲ)",
            "local": "{mandi} ਵਿੱਚ ਹੁਣ ਭਾਅ", "local_fc": "ਅੰਦਾਜ਼ਾ {amt}",
            "your_pick": "ਤੁਸੀਂ {mandi} ਬਾਰੇ ਪੁੱਛਿਆ",
            "badge_demo": "ਡੈਮੋ ਡਾਟਾ", "badge_real": "ਅਸਲ ਐਗਮਾਰਕਨੈੱਟ ਡਾਟਾ",
            "badge_live": "ਲਾਈਵ ਐਗਮਾਰਕਨੈੱਟ · {date}", "live_price": "ਅੱਜ ਦਾ ਭਾਅ", "range": "ਦਾਇਰਾ", "no_price": "ਅੱਜ ਕੋਈ ਭਾਅ ਨਹੀਂ", "not_reached": "ਐਗਮਾਰਕਨੈੱਟ ਤੋਂ ਜਵਾਬ ਨਹੀਂ", "prediction": "ਅੰਦਾਜ਼ਾ (ਡੈਮੋ ਡਾਟਾ)", "prediction_real": "ਅੰਦਾਜ਼ਾ (ਮਾਡਲ)", "net_today": "ਤੁਹਾਨੂੰ ਮਿਲੇਗਾ / ਕੁਇੰਟਲ", "total_today": "{q} ਕੁਇੰਟਲ 'ਤੇ ਹੱਥ ਵਿੱਚ", "compare_live": "ਅੱਜ ਦੇ ਟਾਪ 3 (ਤੁਹਾਨੂੰ / ਕੁਇੰਟਲ)",
            "suno": "🔊 ਸੁਣੋ", "suno_title": "ਛੋਟਾ ਸਾਰ ਸੁਣੋ",
            "km": "ਕਿ.ਮੀ.", "per_q": "/ਕੁਇੰਟਲ", "best_tag": "ਸਭ ਤੋਂ ਵਧੀਆ", "asked_tag": "ਪੁੱਛੀ",
        },
        "farmer_btn": "👨‍🌾 ਕਿਸਾਨ ਮੋਡ", "farmer_title": "ਛੇਤੀ ਸਲਾਹ: ਫ਼ਸਲ, ਮਾਤਰਾ, ਮੰਡੀ ਚੁਣੋ",
        "form_crop": "ਫ਼ਸਲ", "form_qty": "ਮਾਤਰਾ (ਕੁਇੰਟਲ)", "form_origin": "ਤੁਹਾਡੀ ਮੰਡੀ",
        "form_go": "ਸਭ ਤੋਂ ਵਧੀਆ ਮੰਡੀ ਵਿਖਾਓ", "form_cancel": "ਰੱਦ ਕਰੋ",
        "form_query": "{origin} ਤੋਂ {q} ਕੁਇੰਟਲ {crop} ਕਿੱਥੇ ਵੇਚਾਂ?",
        "chip_and_in": "ਤੇ {mandi} ਵਿੱਚ?", "chip_when": "ਕਦੋਂ ਵੇਚਾਂ?",
        "chip_accuracy": "ਇਹ ਕਿੰਨਾ ਸਹੀ ਹੈ?",
        "tools": {
            "get_recommendations": "ਮੰਡੀ ਸੁਝਾਅ",
            "calculate_profit": "ਮੁਨਾਫ਼ੇ ਦਾ ਹਿਸਾਬ",
            "get_price_forecast": "ਭਾਅ ਦਾ ਅੰਦਾਜ਼ਾ",
            "get_model_info": "ਮਾਡਲ ਦੀ ਸ਼ੁੱਧਤਾ",
            "get_live_price": "ਐਗਮਾਰਕਨੈੱਟ ਅੱਜ ਦਾ ਭਾਅ",
            "get_live_sell_options": "ਐਗਮਾਰਕਨੈੱਟ ਅੱਜ ਕਿੱਥੇ ਵੇਚੀਏ",
            "get_nearest_mandi_options": "ਡਾਟਾ ਵਾਲੀਆਂ ਨੇੜਲੀਆਂ ਮੰਡੀਆਂ",
        },
    },
}

# ── Offline / server-side reply templates ────────────────────────────────────
TEMPLATES = {
    "en": {
        "u": "qtl", "km_u": "km",
        "day": "{n} day", "days": "{n} days", "qty": "{q} quintal",
        "profit": "net profit", "loss": "net LOSS",
        "disclaimer": "Note: This is a forecast estimate, not a guaranteed price.",
        "synthetic": "(These numbers come from synthetic demo data, not live mandi prices.)",
        "excluded": "Not enough real Agmarknet data for {crop} at {mandi}, so I can't give a reliable answer there. {crop} is supported at {ok}.",
        "excluded_none": "Not enough real Agmarknet data for {crop} at {mandi}, and right now {crop} has enough real data at no mandi.",
        "ls_gap_real": "⚠️ Model forecast vs today's real price: {items}. The model's forecast can differ from today's market, so go by today's price.",
        "help": ("I can tell you where to sell, expected mandi prices, net profit and the best time to sell.\n"
                 "Try: \"Where should I sell 10 quintal onion from Amritsar?\""),
        "generic_err": "Sorry, I could not read the price data right now. Please try again.",
        "rate_limit": "Too many requests, please wait a minute and try again.",
        "empty": "Please type a question.",
        "assume_origin": "(Assuming you are selling from {origin}.)",
        "assume_sell": "(Assuming you sell in {mandi}.)",
        "no_options": "Sorry, I could not find selling options for {crop} right now. Data is not available.",
        "head_from": "**{crop} from {origin}**{qty}",
        "best_line": ("Best mandi: **{mandi}**: expected price {price}/{u} (buy price here {buy}/{u}), "
                      "{km} {km_u}, {days}, {pword} **{profit}/{u}**."),
        "total_line": "For {qty}: total {pword} about **{amt}**.",
        "all_loss": "No mandi gives a profit after costs right now, so selling locally may be better.",
        "other_mandis": "Other mandis:",
        "other_line": "{mandi}: {price}/{u}, {km} {km_u}, {days}, {pword} {profit}/{u}",
        "best_time_short": "Best time to sell: {advice}{when}.",
        "when": " (around {date} at {mandi})",
        "advice_now": "Sell now", "advice_wait": "Wait {n} days",
        "bt_head": "**Best time to sell {crop} from {origin}**: {advice}.",
        "bt_date": "Best date: {date} at **{mandi}**.",
        "bt_profit": "Expected net profit: {amt}/{u}.",
        "bt_total": "For {qty}: about {amt}.",
        "no_forecast": "Sorry, no price forecast is available for {crop} in {mandi} right now.",
        "fc_head": "**{crop} price in {mandi}**",
        "fc_current": "Current price: {amt}/{u}.",
        "fc_forecast": "Forecast price: **{amt}/{u}** (about {days} ahead).",
        "fc_buy": "Buy price in Punjab: {amt}/{u}.",
        "profit_err": "Sorry, I could not calculate the profit for that route. Please tell me the sell mandi.",
        "pc_head": "**{crop}: buy {buy}, sell {sell} per {u}, {origin} → {mandi}**",
        "pc_diff": "Price difference: {amt}",
        "pc_transport": "- Transport ({km} {km_u}): {amt}",
        "pc_fee": "- Mandi fee: {amt}",
        "pc_loading": "- Loading/unloading: {amt}",
        "pc_shrink": "- Shrinkage loss: {amt}",
        "pc_holding": "- Holding ({days}): {amt}",
        "pc_net": "{pword_cap}: **{amt}/{u}**.",
        "pm_none": "Sorry, I have no data for selling {crop} from {origin} in {mandi}.",
        "pm_line": ("**{crop}: {origin} → {mandi}**: expected price {price}/{u}, {km} {km_u}, {days}, "
                    "{pword} **{profit}/{u}**."),
        "model_err": "Sorry, model accuracy information is not available right now.",
        "model_head": "**Prediction model: {name}**",
        "model_rmse": "Typical error (RMSE): about {amt}/{u}.",
        "model_r2": "R² score: {r2} (closer to 1 is better).",
        "model_mape": "Average error: {p}%.",
        "model_pick": "It picked the best mandi {p}% of the time in backtests.",
        "live_err": "Sorry, I could not look up today's price for {crop} right now.",
        "live_head": "**{crop}: today's price**",
        "live_head_m": "**{crop} in {mandi}: today's price**",
        "live_real": "Today's real price (Agmarknet, {date}):",
        "live_district": "{market}, {mandi} district",
        "live_range": " (range {lo} to {hi})",
        "live_more": "- ...and {n} more markets.",
        "live_district_note": "({mandi} town market has no entry today; these are other markets in {mandi} district.)",
        "live_missing": "No live price today: {names}.",
        "live_none": "Today's real price (Agmarknet): no live price for {crop} in our mandis today.",
        "live_none_m": "Today's real price (Agmarknet): no live price for {crop} in {mandi} today.",
        "live_api_down": "(The Agmarknet service could not be reached or is not configured.)",
        "pred_label": "Predicted price (model)",
        "pred_label_demo": "Predicted price (model, demo data)",
        "live_pred": "{label}: {amt}/{u} (about {days} ahead).",
        "live_pred_synth": "(The predicted price comes from synthetic demo data; only the Agmarknet line is real.)",
        "live_ask_mandi": "Tell me a mandi (e.g. Ludhiana) to also see the model's predicted price.",
        # Live sell-today (live_sell.py)
        "ls_head": "**Where to sell {crop} today from {origin}{qty}**",
        "ls_based": "Based on today's real Agmarknet prices ({date}):",
        "ls_best": "Best: **{place}**: today's price {price}/{u} (range {lo} to {hi}), {km} {km_u}. After transport {transport}, mandi fee {fee}, loading {loading} and spoilage on the way {spoil}, you get **{net}/{u}**.",
        "ls_total": "For {qty}: about **{amt}** in hand.",
        "ls_next": "Next best:",
        "ls_other": "{place}: {price}/{u}, {km} {km_u}, you get {net}/{u}",
        "ls_place": "{market} ({district} district)",
        "ls_missing": "No price today: {names}.",
        "ls_unreached": "Agmarknet did not respond for: {names} (they may have a price today).",
        "ls_pred": "{label}: the model's best mandi is {mandi}, expected {price}/{u} (in about {days}).",
        "ls_gap": "⚠️ Model forecast vs today's real price: {items}. The model is trained on demo data and may differ from today's market, so go by today's price.",
        "ls_gap_item": "{mandi} {pred} vs {live} ({gap}%)",
        "ls_none": "Today's real price (Agmarknet): no live price for {crop} in our mandis today. Below is the model's answer ({label}):",
        "ls_footer": "(You get = today's price minus transport, mandi fee and loading. No storage. Prices can change during the day.)",
        "card_summary_live": "{crop}: the best place to sell today is {mandi}, you get {net} per quintal after costs.",
        "card_summary_live_total": "For {qty}, about {amt} in hand.",
        # Cards (phase 5): one-line spoken summary for the "Suno" button
        "card_summary": "{crop}: best mandi is {mandi}, {pword} {profit} per quintal.",
        "card_summary_total": "For {qty}, total {pword} about {amt}.",
        "card_summary_time": "Best time: {advice}.",
        "card_summary_pick": "{crop} in {mandi}: {pword} {profit} per quintal.",
        "card_summary_best": "Best mandi is {mandi}, {pword} {profit} per quintal.",
    },
    "hi": {
        "u": "क्विंटल", "km_u": "किमी",
        "day": "{n} दिन", "days": "{n} दिन", "qty": "{q} क्विंटल",
        "profit": "शुद्ध मुनाफ़ा", "loss": "शुद्ध घाटा",
        "disclaimer": "नोट: यह सिर्फ़ अनुमान है, पक्का भाव नहीं।",
        "synthetic": "(ये आंकड़े डेमो (नकली) डेटा से हैं, असली मंडी भाव नहीं।)",
        "excluded": "{mandi} में {crop} का असली एगमार्कनेट डेटा काफ़ी नहीं है, इसलिए वहाँ का भरोसेमंद जवाब नहीं दे सकता। {crop} के लिए ये मंडियाँ उपलब्ध हैं: {ok}।",
        "excluded_none": "{mandi} में {crop} का असली एगमार्कनेट डेटा काफ़ी नहीं है, और अभी किसी भी मंडी में {crop} का काफ़ी असली डेटा नहीं है।",
        "ls_gap_real": "⚠️ मॉडल का अनुमान बनाम आज का असली भाव: {items}। मॉडल का अनुमान आज के बाज़ार से अलग हो सकता है, इसलिए आज का भाव ही मानें।",
        "help": ("मैं बता सकता हूँ कि फसल कहाँ बेचें, मंडी का अनुमानित भाव, शुद्ध मुनाफ़ा और बेचने का सही समय।\n"
                 "पूछिए: \"अमृतसर से 10 क्विंटल प्याज कहाँ बेचूँ?\""),
        "generic_err": "माफ़ कीजिए, अभी भाव का डेटा नहीं पढ़ पाया। कृपया फिर से कोशिश करें।",
        "rate_limit": "बहुत ज़्यादा सवाल आ गए। कृपया एक मिनट रुककर फिर पूछिए।",
        "empty": "कृपया अपना सवाल लिखिए।",
        "assume_origin": "(मान लिया है कि आप {origin} से बेच रहे हैं।)",
        "assume_sell": "(मान लिया है कि आप {mandi} में बेचेंगे।)",
        "no_options": "माफ़ कीजिए, अभी {crop} बेचने की जानकारी नहीं मिली। डेटा उपलब्ध नहीं है।",
        "head_from": "**{origin} से {crop}**{qty}",
        "best_line": ("सबसे अच्छी मंडी: **{mandi}**: अनुमानित भाव {price}/{u} (यहाँ खरीद भाव {buy}/{u}), "
                      "{km} {km_u}, {days}, {pword} **{profit}/{u}**।"),
        "total_line": "{qty} के लिए: कुल {pword} लगभग **{amt}**।",
        "all_loss": "अभी खर्चा निकालकर किसी मंडी में मुनाफ़ा नहीं है, इसलिए पास की मंडी में बेचना बेहतर हो सकता है।",
        "other_mandis": "दूसरी मंडियाँ:",
        "other_line": "{mandi}: {price}/{u}, {km} {km_u}, {days}, {pword} {profit}/{u}",
        "best_time_short": "बेचने का सही समय: {advice}{when}।",
        "when": " ({date} के आसपास, {mandi} में)",
        "advice_now": "अभी बेचें", "advice_wait": "{n} दिन रुकें",
        "bt_head": "**{origin} से {crop} बेचने का सही समय**: {advice}।",
        "bt_date": "सबसे अच्छी तारीख: {date}, **{mandi}** में।",
        "bt_profit": "अनुमानित शुद्ध मुनाफ़ा: {amt}/{u}।",
        "bt_total": "{qty} के लिए: लगभग {amt}।",
        "no_forecast": "माफ़ कीजिए, अभी {mandi} में {crop} का अनुमानित भाव उपलब्ध नहीं है।",
        "fc_head": "**{mandi} में {crop} का भाव**",
        "fc_current": "अभी का भाव: {amt}/{u}।",
        "fc_forecast": "अनुमानित भाव: **{amt}/{u}** (लगभग {days} बाद)।",
        "fc_buy": "पंजाब में खरीद भाव: {amt}/{u}।",
        "profit_err": "माफ़ कीजिए, इस रास्ते का मुनाफ़ा नहीं निकल पाया। कृपया बिक्री मंडी बताइए।",
        "pc_head": "**{crop}: खरीद {buy}, बिक्री {sell} प्रति {u}, {origin} → {mandi}**",
        "pc_diff": "भाव का अंतर: {amt}",
        "pc_transport": "- ढुलाई ({km} {km_u}): {amt}",
        "pc_fee": "- मंडी शुल्क: {amt}",
        "pc_loading": "- लदाई/उतराई: {amt}",
        "pc_shrink": "- सूखने/खराबी का नुकसान: {amt}",
        "pc_holding": "- रखने का खर्चा ({days}): {amt}",
        "pc_net": "{pword_cap}: **{amt}/{u}**।",
        "pm_none": "माफ़ कीजिए, {origin} से {mandi} में {crop} बेचने का डेटा नहीं है।",
        "pm_line": ("**{crop}: {origin} → {mandi}**: अनुमानित भाव {price}/{u}, {km} {km_u}, {days}, "
                    "{pword} **{profit}/{u}**।"),
        "model_err": "माफ़ कीजिए, अभी मॉडल की सटीकता की जानकारी उपलब्ध नहीं है।",
        "model_head": "**अनुमान लगाने वाला मॉडल: {name}**",
        "model_rmse": "आम तौर पर गलती (RMSE): लगभग {amt}/{u}।",
        "model_r2": "R² स्कोर: {r2} (1 के जितना पास, उतना अच्छा)।",
        "model_mape": "औसत गलती: {p}%।",
        "model_pick": "पुराने आंकड़ों की जाँच में इसने {p}% बार सबसे अच्छी मंडी चुनी।",
        "live_err": "माफ़ कीजिए, अभी {crop} का आज का भाव नहीं मिल पाया।",
        "live_head": "**{crop}: आज का भाव**",
        "live_head_m": "**{mandi} में {crop}: आज का भाव**",
        "live_real": "आज का असली भाव (एगमार्कनेट, {date}):",
        "live_district": "{market}, {mandi} ज़िला",
        "live_range": " (दायरा {lo} से {hi})",
        "live_more": "- ...और {n} मंडियाँ।",
        "live_district_note": "({mandi} शहर की मंडी का आज कोई भाव नहीं है; ये {mandi} ज़िले की दूसरी मंडियाँ हैं।)",
        "live_missing": "आज कोई असली भाव नहीं: {names}।",
        "live_none": "आज का असली भाव (एगमार्कनेट): आज हमारी मंडियों में {crop} का कोई भाव नहीं है।",
        "live_none_m": "आज का असली भाव (एगमार्कनेट): आज {mandi} में {crop} का कोई भाव नहीं है।",
        "live_api_down": "(एगमार्कनेट सेवा से संपर्क नहीं हो पाया या वह सेट नहीं है।)",
        "pred_label": "अनुमानित भाव (मॉडल)",
        "pred_label_demo": "अनुमानित भाव (मॉडल, डेमो डेटा)",
        "live_pred": "{label}: {amt}/{u} (लगभग {days} बाद)।",
        "live_pred_synth": "(अनुमानित भाव डेमो डेटा से है; सिर्फ़ एगमार्कनेट वाला भाव असली है।)",
        "live_ask_mandi": "मॉडल का अनुमानित भाव भी देखने के लिए मंडी का नाम बताइए (जैसे लुधियाना)।",
        # Live sell-today (live_sell.py)
        "ls_head": "**{origin} से {crop}{qty}: आज कहाँ बेचें**",
        "ls_based": "आज के असली एगमार्कनेट भाव के आधार पर ({date}):",
        "ls_best": "सबसे अच्छा: **{place}**: आज का भाव {price}/{u} (दायरा {lo} से {hi}), {km} {km_u}। ढुलाई {transport}, मंडी शुल्क {fee}, लदाई {loading} और रास्ते की खराबी {spoil} के बाद आपको **{net}/{u}** मिलेंगे।",
        "ls_total": "{qty} के लिए: लगभग **{amt}** हाथ में।",
        "ls_next": "अगले अच्छे विकल्प:",
        "ls_other": "{place}: {price}/{u}, {km} {km_u}, आपको {net}/{u}",
        "ls_place": "{market} ({district} ज़िला)",
        "ls_missing": "आज कोई भाव नहीं: {names}।",
        "ls_unreached": "एगमार्कनेट से जवाब नहीं आया: {names} (वहाँ आज भाव हो सकता है)।",
        "ls_pred": "{label}: मॉडल के हिसाब से सबसे अच्छी मंडी {mandi} है, अनुमानित भाव {price}/{u} (लगभग {days} बाद)।",
        "ls_gap": "⚠️ मॉडल का अनुमान बनाम आज का असली भाव: {items}। मॉडल डेमो डेटा पर बना है और आज के बाज़ार से अलग हो सकता है, इसलिए आज का भाव ही मानें।",
        "ls_gap_item": "{mandi} {pred} बनाम {live} ({gap}%)",
        "ls_none": "आज का असली भाव (एगमार्कनेट): आज हमारी मंडियों में {crop} का कोई भाव नहीं है। नीचे मॉडल का जवाब है ({label}):",
        "ls_footer": "(आपको मिलेगा = आज का भाव घटा ढुलाई, मंडी शुल्क और लदाई। भंडारण नहीं। दिन में भाव बदल सकते हैं।)",
        "card_summary_live": "{crop}: आज बेचने के लिए सबसे अच्छी जगह {mandi} है, ख़र्च के बाद {net} प्रति क्विंटल।",
        "card_summary_live_total": "{qty} के लिए लगभग {amt} हाथ में।",
        # Cards (phase 5)
        "card_summary": "{crop}: सबसे अच्छी मंडी {mandi} है, {pword} {profit} प्रति क्विंटल।",
        "card_summary_total": "{qty} पर कुल {pword} लगभग {amt}।",
        "card_summary_time": "सही समय: {advice}।",
        "card_summary_pick": "{mandi} में {crop}: {pword} {profit} प्रति क्विंटल।",
        "card_summary_best": "सबसे अच्छी मंडी {mandi} है, {pword} {profit} प्रति क्विंटल।",
    },
    "pa": {
        "u": "ਕੁਇੰਟਲ", "km_u": "ਕਿ.ਮੀ.",
        "day": "{n} ਦਿਨ", "days": "{n} ਦਿਨ", "qty": "{q} ਕੁਇੰਟਲ",
        "profit": "ਸ਼ੁੱਧ ਮੁਨਾਫ਼ਾ", "loss": "ਸ਼ੁੱਧ ਘਾਟਾ",
        "disclaimer": "ਨੋਟ: ਇਹ ਸਿਰਫ਼ ਅੰਦਾਜ਼ਾ ਹੈ, ਪੱਕਾ ਭਾਅ ਨਹੀਂ।",
        "synthetic": "(ਇਹ ਅੰਕੜੇ ਡੈਮੋ (ਨਕਲੀ) ਡਾਟਾ ਤੋਂ ਹਨ, ਅਸਲ ਮੰਡੀ ਭਾਅ ਨਹੀਂ।)",
        "excluded": "{mandi} ਵਿੱਚ {crop} ਦਾ ਅਸਲ ਐਗਮਾਰਕਨੈੱਟ ਡਾਟਾ ਕਾਫ਼ੀ ਨਹੀਂ ਹੈ, ਇਸ ਲਈ ਉੱਥੇ ਦਾ ਭਰੋਸੇਯੋਗ ਜਵਾਬ ਨਹੀਂ ਦੇ ਸਕਦਾ। {crop} ਲਈ ਇਹ ਮੰਡੀਆਂ ਉਪਲਬਧ ਹਨ: {ok}।",
        "excluded_none": "{mandi} ਵਿੱਚ {crop} ਦਾ ਅਸਲ ਐਗਮਾਰਕਨੈੱਟ ਡਾਟਾ ਕਾਫ਼ੀ ਨਹੀਂ ਹੈ, ਅਤੇ ਹਾਲੇ ਕਿਸੇ ਵੀ ਮੰਡੀ ਵਿੱਚ {crop} ਦਾ ਕਾਫ਼ੀ ਅਸਲ ਡਾਟਾ ਨਹੀਂ ਹੈ।",
        "ls_gap_real": "⚠️ ਮਾਡਲ ਦਾ ਅੰਦਾਜ਼ਾ ਬਨਾਮ ਅੱਜ ਦਾ ਅਸਲ ਭਾਅ: {items}। ਮਾਡਲ ਦਾ ਅੰਦਾਜ਼ਾ ਅੱਜ ਦੀ ਮੰਡੀ ਤੋਂ ਵੱਖਰਾ ਹੋ ਸਕਦਾ ਹੈ, ਇਸ ਲਈ ਅੱਜ ਦਾ ਭਾਅ ਹੀ ਮੰਨੋ।",
        "help": ("ਮੈਂ ਦੱਸ ਸਕਦਾ ਹਾਂ ਕਿ ਫ਼ਸਲ ਕਿੱਥੇ ਵੇਚਣੀ ਹੈ, ਮੰਡੀ ਦਾ ਅੰਦਾਜ਼ਨ ਭਾਅ, ਸ਼ੁੱਧ ਮੁਨਾਫ਼ਾ ਅਤੇ ਵੇਚਣ ਦਾ ਸਹੀ ਸਮਾਂ।\n"
                 "ਪੁੱਛੋ: \"ਅੰਮ੍ਰਿਤਸਰ ਤੋਂ 10 ਕੁਇੰਟਲ ਪਿਆਜ਼ ਕਿੱਥੇ ਵੇਚਾਂ?\""),
        "generic_err": "ਮਾਫ਼ ਕਰਨਾ, ਹੁਣ ਭਾਅ ਦਾ ਡਾਟਾ ਨਹੀਂ ਪੜ੍ਹ ਸਕਿਆ। ਕਿਰਪਾ ਕਰਕੇ ਮੁੜ ਕੋਸ਼ਿਸ਼ ਕਰੋ।",
        "rate_limit": "ਬਹੁਤ ਜ਼ਿਆਦਾ ਸਵਾਲ ਆ ਗਏ। ਕਿਰਪਾ ਕਰਕੇ ਇੱਕ ਮਿੰਟ ਰੁਕ ਕੇ ਮੁੜ ਪੁੱਛੋ।",
        "empty": "ਕਿਰਪਾ ਕਰਕੇ ਆਪਣਾ ਸਵਾਲ ਲਿਖੋ।",
        "assume_origin": "(ਮੰਨ ਲਿਆ ਹੈ ਕਿ ਤੁਸੀਂ {origin} ਤੋਂ ਵੇਚ ਰਹੇ ਹੋ।)",
        "assume_sell": "(ਮੰਨ ਲਿਆ ਹੈ ਕਿ ਤੁਸੀਂ {mandi} ਵਿੱਚ ਵੇਚੋਗੇ।)",
        "no_options": "ਮਾਫ਼ ਕਰਨਾ, ਹੁਣ {crop} ਵੇਚਣ ਦੀ ਜਾਣਕਾਰੀ ਨਹੀਂ ਮਿਲੀ। ਡਾਟਾ ਉਪਲਬਧ ਨਹੀਂ ਹੈ।",
        "head_from": "**{origin} ਤੋਂ {crop}**{qty}",
        "best_line": ("ਸਭ ਤੋਂ ਵਧੀਆ ਮੰਡੀ: **{mandi}**: ਅੰਦਾਜ਼ਨ ਭਾਅ {price}/{u} (ਇੱਥੇ ਖ਼ਰੀਦ ਭਾਅ {buy}/{u}), "
                      "{km} {km_u}, {days}, {pword} **{profit}/{u}**।"),
        "total_line": "{qty} ਲਈ: ਕੁੱਲ {pword} ਲਗਭਗ **{amt}**।",
        "all_loss": "ਹੁਣ ਖ਼ਰਚਾ ਕੱਢ ਕੇ ਕਿਸੇ ਮੰਡੀ ਵਿੱਚ ਮੁਨਾਫ਼ਾ ਨਹੀਂ, ਇਸ ਲਈ ਨੇੜੇ ਦੀ ਮੰਡੀ ਵਿੱਚ ਵੇਚਣਾ ਬਿਹਤਰ ਹੋ ਸਕਦਾ ਹੈ।",
        "other_mandis": "ਹੋਰ ਮੰਡੀਆਂ:",
        "other_line": "{mandi}: {price}/{u}, {km} {km_u}, {days}, {pword} {profit}/{u}",
        "best_time_short": "ਵੇਚਣ ਦਾ ਸਹੀ ਸਮਾਂ: {advice}{when}।",
        "when": " ({date} ਦੇ ਆਸ-ਪਾਸ, {mandi} ਵਿੱਚ)",
        "advice_now": "ਹੁਣੇ ਵੇਚੋ", "advice_wait": "{n} ਦਿਨ ਰੁਕੋ",
        "bt_head": "**{origin} ਤੋਂ {crop} ਵੇਚਣ ਦਾ ਸਹੀ ਸਮਾਂ**: {advice}।",
        "bt_date": "ਸਭ ਤੋਂ ਵਧੀਆ ਤਾਰੀਖ਼: {date}, **{mandi}** ਵਿੱਚ।",
        "bt_profit": "ਅੰਦਾਜ਼ਨ ਸ਼ੁੱਧ ਮੁਨਾਫ਼ਾ: {amt}/{u}।",
        "bt_total": "{qty} ਲਈ: ਲਗਭਗ {amt}।",
        "no_forecast": "ਮਾਫ਼ ਕਰਨਾ, ਹੁਣ {mandi} ਵਿੱਚ {crop} ਦਾ ਅੰਦਾਜ਼ਨ ਭਾਅ ਉਪਲਬਧ ਨਹੀਂ।",
        "fc_head": "**{mandi} ਵਿੱਚ {crop} ਦਾ ਭਾਅ**",
        "fc_current": "ਹੁਣ ਦਾ ਭਾਅ: {amt}/{u}।",
        "fc_forecast": "ਅੰਦਾਜ਼ਨ ਭਾਅ: **{amt}/{u}** (ਲਗਭਗ {days} ਬਾਅਦ)।",
        "fc_buy": "ਪੰਜਾਬ ਵਿੱਚ ਖ਼ਰੀਦ ਭਾਅ: {amt}/{u}।",
        "profit_err": "ਮਾਫ਼ ਕਰਨਾ, ਇਸ ਰਸਤੇ ਦਾ ਮੁਨਾਫ਼ਾ ਨਹੀਂ ਨਿਕਲ ਸਕਿਆ। ਕਿਰਪਾ ਕਰਕੇ ਵਿਕਰੀ ਮੰਡੀ ਦੱਸੋ।",
        "pc_head": "**{crop}: ਖ਼ਰੀਦ {buy}, ਵਿਕਰੀ {sell} ਪ੍ਰਤੀ {u}, {origin} → {mandi}**",
        "pc_diff": "ਭਾਅ ਦਾ ਫ਼ਰਕ: {amt}",
        "pc_transport": "- ਢੋਆ-ਢੁਆਈ ({km} {km_u}): {amt}",
        "pc_fee": "- ਮੰਡੀ ਫ਼ੀਸ: {amt}",
        "pc_loading": "- ਲਦਾਈ/ਉਤਰਾਈ: {amt}",
        "pc_shrink": "- ਸੁੱਕਣ/ਖ਼ਰਾਬੀ ਦਾ ਨੁਕਸਾਨ: {amt}",
        "pc_holding": "- ਰੱਖਣ ਦਾ ਖ਼ਰਚਾ ({days}): {amt}",
        "pc_net": "{pword_cap}: **{amt}/{u}**।",
        "pm_none": "ਮਾਫ਼ ਕਰਨਾ, {origin} ਤੋਂ {mandi} ਵਿੱਚ {crop} ਵੇਚਣ ਦਾ ਡਾਟਾ ਨਹੀਂ ਹੈ।",
        "pm_line": ("**{crop}: {origin} → {mandi}**: ਅੰਦਾਜ਼ਨ ਭਾਅ {price}/{u}, {km} {km_u}, {days}, "
                    "{pword} **{profit}/{u}**।"),
        "model_err": "ਮਾਫ਼ ਕਰਨਾ, ਹੁਣ ਮਾਡਲ ਦੀ ਸ਼ੁੱਧਤਾ ਦੀ ਜਾਣਕਾਰੀ ਉਪਲਬਧ ਨਹੀਂ ਹੈ।",
        "model_head": "**ਅੰਦਾਜ਼ਾ ਲਾਉਣ ਵਾਲਾ ਮਾਡਲ: {name}**",
        "model_rmse": "ਆਮ ਤੌਰ ਤੇ ਗ਼ਲਤੀ (RMSE): ਲਗਭਗ {amt}/{u}।",
        "model_r2": "R² ਸਕੋਰ: {r2} (1 ਦੇ ਜਿੰਨਾ ਨੇੜੇ, ਓਨਾ ਵਧੀਆ)।",
        "model_mape": "ਔਸਤ ਗ਼ਲਤੀ: {p}%।",
        "model_pick": "ਪੁਰਾਣੇ ਅੰਕੜਿਆਂ ਦੀ ਜਾਂਚ ਵਿੱਚ ਇਸ ਨੇ {p}% ਵਾਰ ਸਭ ਤੋਂ ਵਧੀਆ ਮੰਡੀ ਚੁਣੀ।",
        "live_err": "ਮਾਫ਼ ਕਰਨਾ, ਹੁਣ {crop} ਦਾ ਅੱਜ ਦਾ ਭਾਅ ਨਹੀਂ ਮਿਲ ਸਕਿਆ।",
        "live_head": "**{crop}: ਅੱਜ ਦਾ ਭਾਅ**",
        "live_head_m": "**{mandi} ਵਿੱਚ {crop}: ਅੱਜ ਦਾ ਭਾਅ**",
        "live_real": "ਅੱਜ ਦਾ ਅਸਲ ਭਾਅ (ਐਗਮਾਰਕਨੈੱਟ, {date}):",
        "live_district": "{market}, {mandi} ਜ਼ਿਲ੍ਹਾ",
        "live_range": " (ਦਾਇਰਾ {lo} ਤੋਂ {hi})",
        "live_more": "- ...ਅਤੇ {n} ਹੋਰ ਮੰਡੀਆਂ।",
        "live_district_note": "({mandi} ਸ਼ਹਿਰ ਦੀ ਮੰਡੀ ਦਾ ਅੱਜ ਕੋਈ ਭਾਅ ਨਹੀਂ; ਇਹ {mandi} ਜ਼ਿਲ੍ਹੇ ਦੀਆਂ ਹੋਰ ਮੰਡੀਆਂ ਹਨ।)",
        "live_missing": "ਅੱਜ ਕੋਈ ਅਸਲ ਭਾਅ ਨਹੀਂ: {names}।",
        "live_none": "ਅੱਜ ਦਾ ਅਸਲ ਭਾਅ (ਐਗਮਾਰਕਨੈੱਟ): ਅੱਜ ਸਾਡੀਆਂ ਮੰਡੀਆਂ ਵਿੱਚ {crop} ਦਾ ਕੋਈ ਭਾਅ ਨਹੀਂ।",
        "live_none_m": "ਅੱਜ ਦਾ ਅਸਲ ਭਾਅ (ਐਗਮਾਰਕਨੈੱਟ): ਅੱਜ {mandi} ਵਿੱਚ {crop} ਦਾ ਕੋਈ ਭਾਅ ਨਹੀਂ।",
        "live_api_down": "(ਐਗਮਾਰਕਨੈੱਟ ਸੇਵਾ ਨਾਲ ਸੰਪਰਕ ਨਹੀਂ ਹੋ ਸਕਿਆ ਜਾਂ ਉਹ ਸੈੱਟ ਨਹੀਂ ਹੈ।)",
        "pred_label": "ਅੰਦਾਜ਼ਨ ਭਾਅ (ਮਾਡਲ)",
        "pred_label_demo": "ਅੰਦਾਜ਼ਨ ਭਾਅ (ਮਾਡਲ, ਡੈਮੋ ਡਾਟਾ)",
        "live_pred": "{label}: {amt}/{u} (ਲਗਭਗ {days} ਬਾਅਦ)।",
        "live_pred_synth": "(ਅੰਦਾਜ਼ਨ ਭਾਅ ਡੈਮੋ ਡਾਟਾ ਤੋਂ ਹੈ; ਸਿਰਫ਼ ਐਗਮਾਰਕਨੈੱਟ ਵਾਲਾ ਭਾਅ ਅਸਲ ਹੈ।)",
        "live_ask_mandi": "ਮਾਡਲ ਦਾ ਅੰਦਾਜ਼ਨ ਭਾਅ ਵੀ ਵੇਖਣ ਲਈ ਮੰਡੀ ਦਾ ਨਾਂ ਦੱਸੋ (ਜਿਵੇਂ ਲੁਧਿਆਣਾ)।",
        # Live sell-today (live_sell.py)
        "ls_head": "**{origin} ਤੋਂ {crop}{qty}: ਅੱਜ ਕਿੱਥੇ ਵੇਚੀਏ**",
        "ls_based": "ਅੱਜ ਦੇ ਅਸਲ ਐਗਮਾਰਕਨੈੱਟ ਭਾਅ ਦੇ ਆਧਾਰ 'ਤੇ ({date}):",
        "ls_best": "ਸਭ ਤੋਂ ਵਧੀਆ: **{place}**: ਅੱਜ ਦਾ ਭਾਅ {price}/{u} (ਦਾਇਰਾ {lo} ਤੋਂ {hi}), {km} {km_u}। ਢੋਆ-ਢੁਆਈ {transport}, ਮੰਡੀ ਫੀਸ {fee}, ਲਦਾਈ {loading} ਅਤੇ ਰਸਤੇ ਦੀ ਖ਼ਰਾਬੀ {spoil} ਤੋਂ ਬਾਅਦ ਤੁਹਾਨੂੰ **{net}/{u}** ਮਿਲਣਗੇ।",
        "ls_total": "{qty} ਲਈ: ਲਗਭਗ **{amt}** ਹੱਥ ਵਿੱਚ।",
        "ls_next": "ਅਗਲੇ ਵਧੀਆ ਵਿਕਲਪ:",
        "ls_other": "{place}: {price}/{u}, {km} {km_u}, ਤੁਹਾਨੂੰ {net}/{u}",
        "ls_place": "{market} ({district} ਜ਼ਿਲ੍ਹਾ)",
        "ls_missing": "ਅੱਜ ਕੋਈ ਭਾਅ ਨਹੀਂ: {names}।",
        "ls_unreached": "ਐਗਮਾਰਕਨੈੱਟ ਤੋਂ ਜਵਾਬ ਨਹੀਂ ਆਇਆ: {names} (ਉੱਥੇ ਅੱਜ ਭਾਅ ਹੋ ਸਕਦਾ ਹੈ)।",
        "ls_pred": "{label}: ਮਾਡਲ ਮੁਤਾਬਕ ਸਭ ਤੋਂ ਵਧੀਆ ਮੰਡੀ {mandi} ਹੈ, ਅੰਦਾਜ਼ਨ ਭਾਅ {price}/{u} (ਲਗਭਗ {days} ਬਾਅਦ)।",
        "ls_gap": "⚠️ ਮਾਡਲ ਦਾ ਅੰਦਾਜ਼ਾ ਬਨਾਮ ਅੱਜ ਦਾ ਅਸਲ ਭਾਅ: {items}। ਮਾਡਲ ਡੈਮੋ ਡਾਟਾ 'ਤੇ ਬਣਿਆ ਹੈ ਅਤੇ ਅੱਜ ਦੀ ਮੰਡੀ ਤੋਂ ਵੱਖਰਾ ਹੋ ਸਕਦਾ ਹੈ, ਇਸ ਲਈ ਅੱਜ ਦਾ ਭਾਅ ਹੀ ਮੰਨੋ।",
        "ls_gap_item": "{mandi} {pred} ਬਨਾਮ {live} ({gap}%)",
        "ls_none": "ਅੱਜ ਦਾ ਅਸਲ ਭਾਅ (ਐਗਮਾਰਕਨੈੱਟ): ਅੱਜ ਸਾਡੀਆਂ ਮੰਡੀਆਂ ਵਿੱਚ {crop} ਦਾ ਕੋਈ ਭਾਅ ਨਹੀਂ। ਹੇਠਾਂ ਮਾਡਲ ਦਾ ਜਵਾਬ ਹੈ ({label}):",
        "ls_footer": "(ਤੁਹਾਨੂੰ ਮਿਲੇਗਾ = ਅੱਜ ਦਾ ਭਾਅ ਘਟਾ ਢੋਆ-ਢੁਆਈ, ਮੰਡੀ ਫੀਸ ਅਤੇ ਲਦਾਈ। ਸਟੋਰੇਜ ਨਹੀਂ। ਦਿਨ ਵਿੱਚ ਭਾਅ ਬਦਲ ਸਕਦੇ ਹਨ।)",
        "card_summary_live": "{crop}: ਅੱਜ ਵੇਚਣ ਲਈ ਸਭ ਤੋਂ ਵਧੀਆ ਥਾਂ {mandi} ਹੈ, ਖ਼ਰਚੇ ਤੋਂ ਬਾਅਦ {net} ਪ੍ਰਤੀ ਕੁਇੰਟਲ।",
        "card_summary_live_total": "{qty} ਲਈ ਲਗਭਗ {amt} ਹੱਥ ਵਿੱਚ।",
        # Cards (phase 5)
        "card_summary": "{crop}: ਸਭ ਤੋਂ ਵਧੀਆ ਮੰਡੀ {mandi} ਹੈ, {pword} {profit} ਪ੍ਰਤੀ ਕੁਇੰਟਲ।",
        "card_summary_total": "{qty} ਤੇ ਕੁੱਲ {pword} ਲਗਭਗ {amt}।",
        "card_summary_time": "ਸਹੀ ਸਮਾਂ: {advice}।",
        "card_summary_pick": "{mandi} ਵਿੱਚ {crop}: {pword} {profit} ਪ੍ਰਤੀ ਕੁਇੰਟਲ।",
        "card_summary_best": "ਸਭ ਤੋਂ ਵਧੀਆ ਮੰਡੀ {mandi} ਹੈ, {pword} {profit} ਪ੍ਰਤੀ ਕੁਇੰਟਲ।",
    },
}


def norm_lang(lang) -> str:
    """Return a supported language code, or the default."""
    lang = str(lang or "").strip().lower()[:5]
    return lang if lang in LANGS else DEFAULT_LANG


def t(lang: str, key: str, **kw) -> str:
    """Fill a reply template in `lang` (falls back to English if a key is missing)."""
    table = TEMPLATES.get(lang) or TEMPLATES["en"]
    tpl = table.get(key) or TEMPLATES["en"][key]
    kw.setdefault("u", table["u"])
    kw.setdefault("km_u", table["km_u"])
    return tpl.format(**kw)


_WAIT_RE = re.compile(r"wait\s+(\d+)\s+days?", re.I)


def translate_advice(advice: str, lang: str) -> str:
    """'Sell now' / 'Wait N days' (best_time_to_sell.py) -> reply language; other text unchanged."""
    a = (advice or "").strip()
    if a.lower() == "sell now":
        return t(lang, "advice_now")
    m = _WAIT_RE.fullmatch(a)
    if m:
        return t(lang, "advice_wait", n=m.group(1))
    return a


# ── Interactive conversation (phase 7): slot questions, follow-up chips, sell-today-vs-wait,
#    quantity stepper, WhatsApp share, live prices strip, hands-free. Merged into the tables
#    above so t() and /chat_i18n.js pick them up. Labels only: every number is filled in by the
#    caller from a tool result (the "3" / "7" in fu_wait / timing labels are fixed horizons).
_FLOW_TEMPLATES = {
    "en": {
        "ask_crop": "Which crop do you want to sell? Tap one below, or type it.",
        "ask_qty": "How much {crop} do you have? Tap a quantity in quintal, or type a number.",
        "ask_origin": "From which mandi will you sell your {crop}? Tap your mandi below.",
        "ask_retry": "Sorry, I did not get that.",
        "slot_qty": "{q} quintal", "slot_from": "from {origin}",
        "fu_wait": "Wait 3 days?", "fu_cost": "Cost to {mandi}?", "fu_today": "Today's price?",
        "fu_where": "Where to sell?", "fu_when": "When to sell?", "fu_accuracy": "How accurate is this?",
        "fu_and_in": "And in {mandi}?", "fu_where_crop": "Where to sell {crop}?",
        "fu_today_crop": "Today's {crop} price?",
        "tm_head": "**Sell today or wait?** · {label}",
        "tm_demo": "Prediction (demo data)", "tm_model": "Prediction (model)",
        "tm_today": "Today", "tm_in": "In {n} days",
        "tm_line": "- {when}: {mandi}, {pword} {amt}/{u}{tag}", "tm_best_tag": " ← best",
        "cost_head": "**Cost to sell {crop} in {mandi}** (from {origin}): buy price {buy}/{u}, expected price {sell}/{u}",
        "cost_total": "Total cost: {amt}/{u}",
    },
    "hi": {
        "ask_crop": "कौन सी फसल बेचनी है? नीचे से चुनिए या लिखिए।",
        "ask_qty": "आपके पास कितने क्विंटल {crop} है? नीचे से चुनिए या संख्या लिखिए।",
        "ask_origin": "आप {crop} किस मंडी से बेचेंगे? नीचे अपनी मंडी चुनिए।",
        "ask_retry": "माफ़ कीजिए, समझ नहीं पाया।",
        "slot_qty": "{q} क्विंटल", "slot_from": "{origin} से",
        "fu_wait": "3 दिन रुकूँ?", "fu_cost": "{mandi} तक खर्चा कितना?", "fu_today": "आज का भाव?",
        "fu_where": "कहाँ बेचूँ?", "fu_when": "कब बेचूँ?", "fu_accuracy": "यह कितना सटीक है?",
        "fu_and_in": "और {mandi} में?", "fu_where_crop": "{crop} कहाँ बेचूँ?",
        "fu_today_crop": "आज {crop} का भाव?",
        "tm_head": "**आज बेचें या रुकें?** · {label}",
        "tm_demo": "अनुमान (डेमो डेटा)", "tm_model": "अनुमान (मॉडल)",
        "tm_today": "आज", "tm_in": "{n} दिन बाद",
        "tm_line": "- {when}: {mandi}, {pword} {amt}/{u}{tag}", "tm_best_tag": " ← सबसे अच्छा",
        "cost_head": "**{mandi} में {crop} बेचने का खर्चा** ({origin} से): खरीद भाव {buy}/{u}, अनुमानित भाव {sell}/{u}",
        "cost_total": "कुल खर्चा: {amt}/{u}",
    },
    "pa": {
        "ask_crop": "ਕਿਹੜੀ ਫ਼ਸਲ ਵੇਚਣੀ ਹੈ? ਹੇਠਾਂ ਚੁਣੋ ਜਾਂ ਲਿਖੋ।",
        "ask_qty": "ਤੁਹਾਡੇ ਕੋਲ ਕਿੰਨੇ ਕੁਇੰਟਲ {crop} ਹੈ? ਹੇਠਾਂ ਚੁਣੋ ਜਾਂ ਗਿਣਤੀ ਲਿਖੋ।",
        "ask_origin": "ਤੁਸੀਂ {crop} ਕਿਹੜੀ ਮੰਡੀ ਤੋਂ ਵੇਚੋਗੇ? ਹੇਠਾਂ ਆਪਣੀ ਮੰਡੀ ਚੁਣੋ।",
        "ask_retry": "ਮਾਫ਼ ਕਰਨਾ, ਸਮਝ ਨਹੀਂ ਆਇਆ।",
        "slot_qty": "{q} ਕੁਇੰਟਲ", "slot_from": "{origin} ਤੋਂ",
        "fu_wait": "3 ਦਿਨ ਰੁਕਾਂ?", "fu_cost": "{mandi} ਤੱਕ ਖਰਚਾ ਕਿੰਨਾ?", "fu_today": "ਅੱਜ ਦਾ ਭਾਅ?",
        "fu_where": "ਕਿੱਥੇ ਵੇਚਾਂ?", "fu_when": "ਕਦੋਂ ਵੇਚਾਂ?", "fu_accuracy": "ਇਹ ਕਿੰਨਾ ਸਹੀ ਹੈ?",
        "fu_and_in": "ਤੇ {mandi} ਵਿੱਚ?", "fu_where_crop": "{crop} ਕਿੱਥੇ ਵੇਚਾਂ?",
        "fu_today_crop": "ਅੱਜ {crop} ਦਾ ਭਾਅ?",
        "tm_head": "**ਅੱਜ ਵੇਚੀਏ ਜਾਂ ਰੁਕੀਏ?** · {label}",
        "tm_demo": "ਅੰਦਾਜ਼ਾ (ਡੈਮੋ ਡਾਟਾ)", "tm_model": "ਅੰਦਾਜ਼ਾ (ਮਾਡਲ)",
        "tm_today": "ਅੱਜ", "tm_in": "{n} ਦਿਨ ਬਾਅਦ",
        "tm_line": "- {when}: {mandi}, {pword} {amt}/{u}{tag}", "tm_best_tag": " ← ਸਭ ਤੋਂ ਵਧੀਆ",
        "cost_head": "**{mandi} ਵਿੱਚ {crop} ਵੇਚਣ ਦਾ ਖਰਚਾ** ({origin} ਤੋਂ): ਖਰੀਦ ਭਾਅ {buy}/{u}, ਅੰਦਾਜ਼ਨ ਭਾਅ {sell}/{u}",
        "cost_total": "ਕੁੱਲ ਖਰਚਾ: {amt}/{u}",
    },
}

_FLOW_UI = {
    "en": {
        "opt_other": "✏️ Other", "other_placeholder": "Type quantity in quintal, e.g. 12",
        "hf_on_title": "Hands-free ON: I listen again after each reply (tap to turn off)",
        "hf_off_title": "Hands-free OFF (tap to turn on)",
        "hf_on_status": "🗣️ Hands-free on: speak after each reply.", "hf_off_status": "🗣️ Hands-free off.",
        "strip_title": "📈 Today's mandi prices (Agmarknet)", "strip_loading": "📈 Loading today's prices…",
        "card": {
            "qty_label": "Quantity (quintal)", "qty_minus": "Less", "qty_plus": "More",
            "timing_title": "Sell today or wait?", "timing_today": "Today", "timing_in": "In {n} days",
            "timing_best": "BEST",
            "share": "Share on WhatsApp", "share_head": "🌾 AgriBot advice: {crop}",
            "share_qty": "Quantity: {q} quintal, from {origin}", "share_from": "From: {origin}",
            "share_best": "Best market: {mandi}",
            "share_net": "Net profit: {amt} per quintal", "share_loss": "Net loss: {amt} per quintal",
            "share_total": "Total for {q} quintal: {amt}", "share_total_loss": "Total loss for {q} quintal: {amt}",
            "share_get": "You get: {amt} per quintal (after transport, fee, loading)",
            "share_get_total": "In hand for {q} quintal: {amt}",
            "share_src_live": "Data: today's real Agmarknet prices ({date})",
            "share_src_demo": "Data: prediction from demo (synthetic) data",
            "share_src_real": "Data: model prediction", "share_date": "Date: {date}",
        },
    },
    "hi": {
        "opt_other": "✏️ दूसरी मात्रा", "other_placeholder": "मात्रा क्विंटल में लिखें, जैसे 12",
        "hf_on_title": "हैंड्स-फ़्री चालू: हर जवाब के बाद मैं फिर सुनूँगा (बंद करने के लिए दबाएँ)",
        "hf_off_title": "हैंड्स-फ़्री बंद (चालू करने के लिए दबाएँ)",
        "hf_on_status": "🗣️ हैंड्स-फ़्री चालू: हर जवाब के बाद बोलिए।", "hf_off_status": "🗣️ हैंड्स-फ़्री बंद।",
        "strip_title": "📈 आज के मंडी भाव (एगमार्कनेट)", "strip_loading": "📈 आज के भाव आ रहे हैं…",
        "card": {
            "qty_label": "मात्रा (क्विंटल)", "qty_minus": "कम", "qty_plus": "ज़्यादा",
            "timing_title": "आज बेचें या रुकें?", "timing_today": "आज", "timing_in": "{n} दिन बाद",
            "timing_best": "सबसे अच्छा",
            "share": "WhatsApp पर भेजें", "share_head": "🌾 एग्रीबॉट सलाह: {crop}",
            "share_qty": "मात्रा: {q} क्विंटल, {origin} से", "share_from": "मंडी: {origin} से",
            "share_best": "सबसे अच्छी मंडी: {mandi}",
            "share_net": "शुद्ध मुनाफ़ा: {amt} प्रति क्विंटल", "share_loss": "शुद्ध घाटा: {amt} प्रति क्विंटल",
            "share_total": "{q} क्विंटल पर कुल: {amt}", "share_total_loss": "{q} क्विंटल पर कुल घाटा: {amt}",
            "share_get": "आपको मिलेगा: {amt} प्रति क्विंटल (भाड़ा, फ़ीस, लदाई के बाद)",
            "share_get_total": "{q} क्विंटल पर हाथ में: {amt}",
            "share_src_live": "डेटा: आज के असली एगमार्कनेट भाव ({date})",
            "share_src_demo": "डेटा: डेमो (नकली) डेटा से अनुमान",
            "share_src_real": "डेटा: मॉडल का अनुमान", "share_date": "तारीख: {date}",
        },
    },
    "pa": {
        "opt_other": "✏️ ਹੋਰ ਮਾਤਰਾ", "other_placeholder": "ਮਾਤਰਾ ਕੁਇੰਟਲ ਵਿੱਚ ਲਿਖੋ, ਜਿਵੇਂ 12",
        "hf_on_title": "ਹੈਂਡਸ-ਫ੍ਰੀ ਚਾਲੂ: ਹਰ ਜਵਾਬ ਤੋਂ ਬਾਅਦ ਮੈਂ ਮੁੜ ਸੁਣਾਂਗਾ (ਬੰਦ ਕਰਨ ਲਈ ਦਬਾਓ)",
        "hf_off_title": "ਹੈਂਡਸ-ਫ੍ਰੀ ਬੰਦ (ਚਾਲੂ ਕਰਨ ਲਈ ਦਬਾਓ)",
        "hf_on_status": "🗣️ ਹੈਂਡਸ-ਫ੍ਰੀ ਚਾਲੂ: ਹਰ ਜਵਾਬ ਤੋਂ ਬਾਅਦ ਬੋਲੋ।", "hf_off_status": "🗣️ ਹੈਂਡਸ-ਫ੍ਰੀ ਬੰਦ।",
        "strip_title": "📈 ਅੱਜ ਦੇ ਮੰਡੀ ਭਾਅ (ਐਗਮਾਰਕਨੈੱਟ)", "strip_loading": "📈 ਅੱਜ ਦੇ ਭਾਅ ਆ ਰਹੇ ਹਨ…",
        "card": {
            "qty_label": "ਮਾਤਰਾ (ਕੁਇੰਟਲ)", "qty_minus": "ਘੱਟ", "qty_plus": "ਵੱਧ",
            "timing_title": "ਅੱਜ ਵੇਚੀਏ ਜਾਂ ਰੁਕੀਏ?", "timing_today": "ਅੱਜ", "timing_in": "{n} ਦਿਨ ਬਾਅਦ",
            "timing_best": "ਸਭ ਤੋਂ ਵਧੀਆ",
            "share": "WhatsApp ਤੇ ਭੇਜੋ", "share_head": "🌾 ਐਗਰੀਬੋਟ ਸਲਾਹ: {crop}",
            "share_qty": "ਮਾਤਰਾ: {q} ਕੁਇੰਟਲ, {origin} ਤੋਂ", "share_from": "ਮੰਡੀ: {origin} ਤੋਂ",
            "share_best": "ਸਭ ਤੋਂ ਵਧੀਆ ਮੰਡੀ: {mandi}",
            "share_net": "ਸ਼ੁੱਧ ਮੁਨਾਫ਼ਾ: {amt} ਪ੍ਰਤੀ ਕੁਇੰਟਲ", "share_loss": "ਸ਼ੁੱਧ ਘਾਟਾ: {amt} ਪ੍ਰਤੀ ਕੁਇੰਟਲ",
            "share_total": "{q} ਕੁਇੰਟਲ ਤੇ ਕੁੱਲ: {amt}", "share_total_loss": "{q} ਕੁਇੰਟਲ ਤੇ ਕੁੱਲ ਘਾਟਾ: {amt}",
            "share_get": "ਤੁਹਾਨੂੰ ਮਿਲੇਗਾ: {amt} ਪ੍ਰਤੀ ਕੁਇੰਟਲ (ਭਾੜਾ, ਫ਼ੀਸ, ਲਦਾਈ ਤੋਂ ਬਾਅਦ)",
            "share_get_total": "{q} ਕੁਇੰਟਲ 'ਤੇ ਹੱਥ ਵਿੱਚ: {amt}",
            "share_src_live": "ਡਾਟਾ: ਅੱਜ ਦੇ ਅਸਲ ਐਗਮਾਰਕਨੈੱਟ ਭਾਅ ({date})",
            "share_src_demo": "ਡਾਟਾ: ਡੈਮੋ (ਨਕਲੀ) ਡਾਟਾ ਤੋਂ ਅੰਦਾਜ਼ਾ",
            "share_src_real": "ਡਾਟਾ: ਮਾਡਲ ਦਾ ਅੰਦਾਜ਼ਾ", "share_date": "ਤਾਰੀਖ: {date}",
        },
    },
}

for _lg in LANGS:
    TEMPLATES[_lg].update(_FLOW_TEMPLATES[_lg])
    _card = _FLOW_UI[_lg].pop("card")
    UI_STRINGS[_lg].update(_FLOW_UI[_lg])
    UI_STRINGS[_lg]["card"].update(_card)


# ── Sell locally (every trip loses money after costs) ────────────────────────
#    The recommendation's "net profit" is the gain over selling at the farmer's own mandi
#    (sell - origin price - costs). When every mandi is negative, the advice is to sell locally.
#    Labels only: every number is filled in by the caller from a tool result.
_LOCAL_TEMPLATES = {
    "en": {
        "local_best": ("Best option: **sell locally in {origin}** at about **{price}/{u}** (latest price there). "
                       "Taking it to another mandi gives you less after transport and costs."),
        "local_total": "For {qty}: about **{amt}** at that price.",
        "local_vs_head": "Compared with selling in {origin}:",
        "local_vs_line": "{mandi}: expected {price}/{u}, {km} {km_u}, {days}, you get **{amt}/{u} less**",
        "local_vs_total": "Even the best trip ({mandi}) would leave you about **{amt}** less for {qty}.",
        "local_note": "Selling locally in {origin} (about {price}/{u}) gives you more than this trip.",
        "local_time": "No mandi beats selling locally in {origin} right now, so sell locally (about {price}/{u}).",
        "tm_all_loss": "(Every option above gives less than selling locally in {origin}.)",
        "ls_pred_local": "{label}: the model also expects no mandi to beat selling locally in {origin}.",
        "excluded_punjab": ("Not enough real Agmarknet data for {crop} at our Punjab mandis ({mandis}), so I can't "
                            "advise where to sell it from there. You can still ask {crop}'s price in {ok}."),
        "card_summary_local": "{crop}: best is to sell locally in {origin}, about {price} per quintal. Other mandis give less after costs.",
        "card_summary_local_total": "For {qty}, about {amt}.",
    },
    "hi": {
        "local_best": ("सबसे अच्छा: **{origin} में ही बेचें**, लगभग **{price}/{u}** (वहाँ का ताज़ा भाव)। "
                       "दूसरी मंडी ले जाने पर भाड़ा और खर्चे के बाद कम पैसा मिलेगा।"),
        "local_total": "{qty} के लिए: इस भाव पर लगभग **{amt}**।",
        "local_vs_head": "{origin} में बेचने के मुकाबले:",
        "local_vs_line": "{mandi}: अनुमानित {price}/{u}, {km} {km_u}, {days}, **{amt}/{u} कम** मिलेगा",
        "local_vs_total": "सबसे अच्छी यात्रा ({mandi}) में भी {qty} पर लगभग **{amt}** कम मिलेगा।",
        "local_note": "{origin} में ही बेचने पर (लगभग {price}/{u}) इस यात्रा से ज़्यादा मिलेगा।",
        "local_time": "अभी कोई मंडी {origin} में बेचने से बेहतर नहीं है, इसलिए वहीं बेचें (लगभग {price}/{u})।",
        "tm_all_loss": "(ऊपर का हर विकल्प {origin} में बेचने से कम देता है।)",
        "ls_pred_local": "{label}: मॉडल के अनुसार भी कोई मंडी {origin} में बेचने से बेहतर नहीं है।",
        "excluded_punjab": ("हमारी पंजाब की मंडियों ({mandis}) में {crop} का असली एगमार्कनेट डेटा काफ़ी नहीं है, इसलिए "
                            "वहाँ से कहाँ बेचें यह नहीं बता सकता। आप {ok} में {crop} का भाव पूछ सकते हैं।"),
        "card_summary_local": "{crop}: {origin} में ही बेचना सबसे अच्छा है, लगभग {price} प्रति क्विंटल। दूसरी मंडियों में खर्चे के बाद कम मिलेगा।",
        "card_summary_local_total": "{qty} पर लगभग {amt}।",
    },
    "pa": {
        "local_best": ("ਸਭ ਤੋਂ ਵਧੀਆ: **{origin} ਵਿੱਚ ਹੀ ਵੇਚੋ**, ਲਗਭਗ **{price}/{u}** (ਉੱਥੇ ਦਾ ਤਾਜ਼ਾ ਭਾਅ)। "
                       "ਹੋਰ ਮੰਡੀ ਲੈ ਜਾਣ ਤੇ ਭਾੜੇ ਅਤੇ ਖ਼ਰਚੇ ਤੋਂ ਬਾਅਦ ਘੱਟ ਪੈਸੇ ਮਿਲਣਗੇ।"),
        "local_total": "{qty} ਲਈ: ਇਸ ਭਾਅ ਤੇ ਲਗਭਗ **{amt}**।",
        "local_vs_head": "{origin} ਵਿੱਚ ਵੇਚਣ ਦੇ ਮੁਕਾਬਲੇ:",
        "local_vs_line": "{mandi}: ਅੰਦਾਜ਼ਨ {price}/{u}, {km} {km_u}, {days}, **{amt}/{u} ਘੱਟ** ਮਿਲੇਗਾ",
        "local_vs_total": "ਸਭ ਤੋਂ ਵਧੀਆ ਸਫ਼ਰ ({mandi}) ਵਿੱਚ ਵੀ {qty} ਤੇ ਲਗਭਗ **{amt}** ਘੱਟ ਮਿਲੇਗਾ।",
        "local_note": "{origin} ਵਿੱਚ ਹੀ ਵੇਚਣ ਤੇ (ਲਗਭਗ {price}/{u}) ਇਸ ਸਫ਼ਰ ਨਾਲੋਂ ਵੱਧ ਮਿਲੇਗਾ।",
        "local_time": "ਹੁਣ ਕੋਈ ਮੰਡੀ {origin} ਵਿੱਚ ਵੇਚਣ ਨਾਲੋਂ ਵਧੀਆ ਨਹੀਂ, ਇਸ ਲਈ ਉੱਥੇ ਹੀ ਵੇਚੋ (ਲਗਭਗ {price}/{u})।",
        "tm_all_loss": "(ਉੱਪਰ ਹਰ ਵਿਕਲਪ {origin} ਵਿੱਚ ਵੇਚਣ ਨਾਲੋਂ ਘੱਟ ਦਿੰਦਾ ਹੈ।)",
        "ls_pred_local": "{label}: ਮਾਡਲ ਮੁਤਾਬਕ ਵੀ ਕੋਈ ਮੰਡੀ {origin} ਵਿੱਚ ਵੇਚਣ ਨਾਲੋਂ ਵਧੀਆ ਨਹੀਂ।",
        "excluded_punjab": ("ਸਾਡੀਆਂ ਪੰਜਾਬ ਦੀਆਂ ਮੰਡੀਆਂ ({mandis}) ਵਿੱਚ {crop} ਦਾ ਅਸਲ ਐਗਮਾਰਕਨੈੱਟ ਡਾਟਾ ਕਾਫ਼ੀ ਨਹੀਂ ਹੈ, ਇਸ ਲਈ "
                            "ਉੱਥੋਂ ਕਿੱਥੇ ਵੇਚਣਾ ਹੈ ਇਹ ਨਹੀਂ ਦੱਸ ਸਕਦਾ। ਤੁਸੀਂ {ok} ਵਿੱਚ {crop} ਦਾ ਭਾਅ ਪੁੱਛ ਸਕਦੇ ਹੋ।"),
        "card_summary_local": "{crop}: {origin} ਵਿੱਚ ਹੀ ਵੇਚਣਾ ਸਭ ਤੋਂ ਵਧੀਆ ਹੈ, ਲਗਭਗ {price} ਪ੍ਰਤੀ ਕੁਇੰਟਲ। ਹੋਰ ਮੰਡੀਆਂ ਵਿੱਚ ਖ਼ਰਚੇ ਤੋਂ ਬਾਅਦ ਘੱਟ ਮਿਲੇਗਾ।",
        "card_summary_local_total": "{qty} ਤੇ ਲਗਭਗ {amt}।",
    },
}

_LOCAL_UI = {
    "en": {"sell_local": "Best option: sell locally", "local_price_lbl": "Latest price / quintal",
           "local_value": "Value of {q} quintal", "trip_less": "Best trip: {mandi}, {amt}/qtl less after costs",
           "compare_local": "Other mandis vs selling locally (per quintal)",
           "share_local": "Best option: sell locally in {origin} (about {amt} per quintal)",
           "share_local_total": "Value of {q} quintal: {amt}"},
    "hi": {"sell_local": "सबसे अच्छा: यहीं बेचें", "local_price_lbl": "ताज़ा भाव / क्विंटल",
           "local_value": "{q} क्विंटल की कीमत", "trip_less": "सबसे अच्छी यात्रा: {mandi}, खर्चे के बाद {amt}/क्विंटल कम",
           "compare_local": "यहीं बेचने के मुकाबले दूसरी मंडियाँ (प्रति क्विंटल)",
           "share_local": "सबसे अच्छा: {origin} में ही बेचें (लगभग {amt} प्रति क्विंटल)",
           "share_local_total": "{q} क्विंटल की कीमत: {amt}"},
    "pa": {"sell_local": "ਸਭ ਤੋਂ ਵਧੀਆ: ਇੱਥੇ ਹੀ ਵੇਚੋ", "local_price_lbl": "ਤਾਜ਼ਾ ਭਾਅ / ਕੁਇੰਟਲ",
           "local_value": "{q} ਕੁਇੰਟਲ ਦੀ ਕੀਮਤ", "trip_less": "ਸਭ ਤੋਂ ਵਧੀਆ ਸਫ਼ਰ: {mandi}, ਖ਼ਰਚੇ ਤੋਂ ਬਾਅਦ {amt}/ਕੁਇੰਟਲ ਘੱਟ",
           "compare_local": "ਇੱਥੇ ਵੇਚਣ ਦੇ ਮੁਕਾਬਲੇ ਹੋਰ ਮੰਡੀਆਂ (ਪ੍ਰਤੀ ਕੁਇੰਟਲ)",
           "share_local": "ਸਭ ਤੋਂ ਵਧੀਆ: {origin} ਵਿੱਚ ਹੀ ਵੇਚੋ (ਲਗਭਗ {amt} ਪ੍ਰਤੀ ਕੁਇੰਟਲ)",
           "share_local_total": "{q} ਕੁਇੰਟਲ ਦੀ ਕੀਮਤ: {amt}"},
}

for _lg in LANGS:
    TEMPLATES[_lg].update(_LOCAL_TEMPLATES[_lg])
    UI_STRINGS[_lg]["card"].update(_LOCAL_UI[_lg])


# ── Nearest-mandi fallback (nearest_mandi.py, 2026-12-02) ────────────────────
# Used when the farmer's mandi has no usable data for a crop, or they ask for the nearest mandi.
_NEAREST_TEMPLATES = {
    "en": {
        "nb_head_nodata": "I don't have reliable {crop} prices for {place}, so I checked the nearest mandis that do have {crop} prices:",
        "nb_head_asked": "Nearest mandis with {crop} prices, measured from {place}:",
        "nb_assumed": "(I took {place} as your mandi. Tell me your mandi if it is a different one.)",
        "nb_nearest": "📍 Nearest with data: {name}, {km} km from {place}.",
        "nb_market": "{market} ({district} district, {state})",
        "nb_line": "{i}. {name}: {km} km, {kind} {price}/qtl",
        "nb_live": "today's real price ({date})",
        "nb_forecast": "expected price (model forecast)",
        "nb_net": "→ after transport, mandi fee, loading and transit loss you get {net}/qtl",
        "nb_total": "= {amt} for {qty}",
        "nb_best": "💰 Best return: {name} ({km} km), {net}/qtl after costs",
        "nb_km_note": "(~ = approximate road distance from the map.)",
    },
    "hi": {
        "nb_head_nodata": "{place} में {crop} का भरोसेमंद भाव नहीं है, इसलिए मैंने सबसे नज़दीकी मंडियाँ देखीं जहाँ {crop} का भाव है:",
        "nb_head_asked": "{place} से सबसे नज़दीकी मंडियाँ जहाँ {crop} का भाव है:",
        "nb_assumed": "(मैंने {place} को आपकी मंडी माना है। कोई और मंडी हो तो बताइए।)",
        "nb_nearest": "📍 सबसे नज़दीकी मंडी (भाव के साथ): {name}, {place} से {km} किमी।",
        "nb_market": "{market} ({district} ज़िला, {state})",
        "nb_line": "{i}. {name}: {km} किमी, {kind} {price}/क्विंटल",
        "nb_live": "आज का असली भाव ({date})",
        "nb_forecast": "अनुमानित भाव (मॉडल)",
        "nb_net": "→ ढुलाई, मंडी फीस, लदाई और रास्ते की खराबी के बाद आपको {net}/क्विंटल मिलेंगे",
        "nb_total": "= {qty} के {amt}",
        "nb_best": "💰 सबसे ज़्यादा कमाई: {name} ({km} किमी), खर्च के बाद {net}/क्विंटल",
        "nb_km_note": "(~ = नक्शे से अनुमानित सड़क दूरी।)",
    },
    "pa": {
        "nb_head_nodata": "{place} ਵਿੱਚ {crop} ਦਾ ਭਰੋਸੇਯੋਗ ਭਾਅ ਨਹੀਂ ਹੈ, ਇਸ ਲਈ ਮੈਂ ਸਭ ਤੋਂ ਨੇੜੇ ਦੀਆਂ ਮੰਡੀਆਂ ਵੇਖੀਆਂ ਜਿੱਥੇ {crop} ਦਾ ਭਾਅ ਹੈ:",
        "nb_head_asked": "{place} ਤੋਂ ਸਭ ਤੋਂ ਨੇੜੇ ਦੀਆਂ ਮੰਡੀਆਂ ਜਿੱਥੇ {crop} ਦਾ ਭਾਅ ਹੈ:",
        "nb_assumed": "({place} ਨੂੰ ਤੁਹਾਡੀ ਮੰਡੀ ਮੰਨਿਆ ਹੈ। ਕੋਈ ਹੋਰ ਮੰਡੀ ਹੋਵੇ ਤਾਂ ਦੱਸੋ।)",
        "nb_nearest": "📍 ਸਭ ਤੋਂ ਨੇੜੇ ਦੀ ਮੰਡੀ (ਭਾਅ ਸਮੇਤ): {name}, {place} ਤੋਂ {km} ਕਿਲੋਮੀਟਰ।",
        "nb_market": "{market} ({district} ਜ਼ਿਲ੍ਹਾ, {state})",
        "nb_line": "{i}. {name}: {km} ਕਿਲੋਮੀਟਰ, {kind} {price}/ਕੁਇੰਟਲ",
        "nb_live": "ਅੱਜ ਦਾ ਅਸਲ ਭਾਅ ({date})",
        "nb_forecast": "ਅੰਦਾਜ਼ਨ ਭਾਅ (ਮਾਡਲ)",
        "nb_net": "→ ਢੁਆਈ, ਮੰਡੀ ਫੀਸ, ਲਦਾਈ ਅਤੇ ਰਸਤੇ ਦੇ ਨੁਕਸਾਨ ਤੋਂ ਬਾਅਦ ਤੁਹਾਨੂੰ {net}/ਕੁਇੰਟਲ ਮਿਲਣਗੇ",
        "nb_total": "= {qty} ਦੇ {amt}",
        "nb_best": "💰 ਸਭ ਤੋਂ ਵੱਧ ਕਮਾਈ: {name} ({km} ਕਿਲੋਮੀਟਰ), ਖ਼ਰਚੇ ਤੋਂ ਬਾਅਦ {net}/ਕੁਇੰਟਲ",
        "nb_km_note": "(~ = ਨਕਸ਼ੇ ਤੋਂ ਅੰਦਾਜ਼ਨ ਸੜਕ ਦੂਰੀ।)",
    },
}
for _lg in LANGS:
    TEMPLATES[_lg].update(_NEAREST_TEMPLATES.get(_lg, _NEAREST_TEMPLATES["en"]))
