"""
Message understanding (2026-12-03): intent_router.py + farmer_answers.py, offline, fixture CSVs.

  * every message gets one intent (price_today, mandi_overview, compare, trend, where_to_sell, earnings,
    sell_or_wait, cost, storage, msp, mandi_info, smalltalk, out_of_scope, unclear) with crop, quantity
    (kg / quintal / tonne / number words in hi and pa), mandis and time words
  * missing details come from the conversation first; a question is asked only when the intent truly
    needs a missing detail, ONE at a time, with tap options
  * short follow-ups ("aur?", "Delhi mein?", "kal?", "ਤੇ ਆਲੂ?") reuse the previous intent and swap what changed
  * farmer-style replies: answer first, at most 3 detail lines, same language, no English jargon in hi/pa
  * Gemini mode: free-form questions go to the LLM with tools
"""
import pytest

import chat_engine
import intent_router as ir
import llm_provider
from conftest import ask
from lang_data import LANGS, t

CROP_MENU = [t(lg, "ask_crop") for lg in LANGS] + [t(lg, "ask_crop_any") for lg in LANGS]


def _talk(script, lang="en"):
    h, pending, out = [], None, []
    for msg in script:
        r = ask(msg, lang, h, pending=pending)
        pending = r.get("pending")
        h = (h + [{"role": "user", "content": msg}, {"role": "assistant", "content": r["reply"]}])[-10:]
        out.append(r)
    return out


# ── 1. Routing ───────────────────────────────────────────────────────────────
ROUTES = [
    ("aloo ka rate kya hai", "price_today", "Potato"),
    ("ਅੱਜ ਪਿਆਜ਼ ਦਾ ਭਾਅ ਕੀ ਹੈ?", "price_today", "Onion"),
    ("आज अमृतसर मंडी के भाव", "mandi_overview", None),
    ("Ludhiana ya Delhi kahan zyada bhav aloo", "compare", "Potato"),
    ("kya bhav badh raha hai pyaz ka", "trend", "Onion"),
    ("Where should I sell 10 quintal onion from Amritsar?", "where_to_sell", "Onion"),
    ("10 quintal aloo bechke kitna kamaunga", "earnings", "Potato"),
    ("tamatar abhi bechu ya ruku?", "sell_or_wait", "Tomato"),
    ("mandi fees kitni hai", "cost", None),
    ("tamatar kitne din rakh sakte hai", "storage", "Tomato"),
    ("gehu kab kharidegi sarkar", "msp", "Wheat"),
    ("mandi kab khulti hai", "mandi_info", None),
    ("namaste", "smalltalk", None),
    ("aloo mein keeda lag gaya", "out_of_scope", "Potato"),
    ("asdfgh", "unclear", None),
    ("vyapari 1800 de raha hai aloo ka, sahi hai?", "offer_check", "Potato"),
    ("rate bahut kam hai, ghata ho gaya, kya karun", "distress", None),
    ("mere paas aloo bhi hai pyaaz bhi, pehle kaunsa bechun", "multi_crop", "Potato"),
    ("kis mahine pyaaz sabse mehenga hota hai", "season", "Onion"),
    ("mujhe 2 lakh chahiye, kitna aloo bechna padega", "money_target", "Potato"),
    ("ਅਸੀਂ 3 ਕਿਸਾਨ ਮਿਲ ਕੇ 60 ਕੁਇੰਟਲ ਆਲੂ ਲੈ ਜਾਈਏ ਤਾਂ?", "truck_share", "Potato"),
    ("paisa kab milega mandi mein bechne ke baad", "paperwork", None),
    ("ye rate kahan se aaye", "trust", None),
]


@pytest.mark.parametrize("msg,intent,crop", ROUTES)
def test_every_message_gets_one_intent(msg, intent, crop):
    f = ir.understand(msg, [], "en")
    assert f["intent"] == intent, (msg, f["intent"], f["sub"])
    assert f["crop"] == crop


def test_all_fourteen_intents_are_covered():
    assert {r[1] for r in ROUTES} == set(ir.INTENTS)


@pytest.mark.parametrize("text,qty", [
    ("500 kg pyaz", 5.0), ("2 ton gehun", 20.0), ("12 qtl aloo", 12.0), ("dedh quintal aloo", 1.5),
    ("do ton gehun", 20.0), ("पचास क्विंटल प्याज", 50.0), ("ਢਾਈ ਕੁਇੰਟਲ ਆਲੂ", 2.5), ("300 किलो प्याज", 3.0),
    ("5 km door", None), ("Delhi 436 km", None),
])
def test_quantity_units_and_number_words(text, qty):
    assert ir.parse_quantity(text) == qty


# ── 2. Ask only when truly needed, ONE thing, with tap options ───────────────
@pytest.mark.parametrize("msg,lang", [
    ("Which crops are sold at Amritsar mandi?", "en"), ("What is MSP?", "en"), ("namaste", "hi"),
    ("ਧੰਨਵਾਦ", "pa"), ("mandi fees kitni hai", "en"), ("aaj ke rates", "en"), ("aloo ka bhav", "en"),
    ("asdfgh", "en"), ("मंडी कब खुलती है?", "hi"),
])
def test_no_crop_menu_for_questions_that_need_no_crop(msg, lang):
    r = ask(msg, lang)
    assert r["provider"] != "flow" and r["options"] is None, r["reply"]
    assert not any(m in r["reply"] for m in CROP_MENU)


def test_earnings_asks_crop_then_quantity_one_at_a_time():
    r1, r2, r3 = _talk(["kitna paisa milega?", "🧅 Onion", "25"])
    assert r1["options"]["slot"] == "crop"
    assert r2["options"]["slot"] == "quantity"
    assert r3["options"] is None or r3["options"]["slot"] == "origin"   # mandi asked once, then assumed


def test_details_come_from_the_conversation_before_asking():
    r1, r2 = _talk(["Where should I sell 10 quintal onion from Jalandhar?", "kitna paisa milega Delhi mein?"])
    assert r2["options"] is None                                   # crop, quantity, mandi all known
    rec = next(x for x in r2["tool_results"] if x["tool"] == "get_recommendations")
    assert rec["args"] == {"crop": "Onion", "origin_mandi": "Jalandhar"}
    assert "10 quintal" in r2["reply"]


def test_mandi_is_asked_once_then_assumed():
    replies = _talk(["Where should I sell onion?", "not sure", "Where should I sell tomato?"])
    assert replies[0]["options"]["slot"] == "origin"
    for r in replies[1:]:                     # asked once already: Amritsar is assumed and said, no loop
        assert r["options"] is None and "Amritsar" in r["reply"]


# ── 3. Follow-ups swap only what changed ─────────────────────────────────────
def test_followups_reuse_the_previous_intent():
    h = []
    frames = []
    for m in ["aloo ka rate kya hai", "Amritsar", "kal?", "Delhi mein?"]:
        frames.append(ir.understand(m, h, "en"))
        h += [{"role": "user", "content": m}, {"role": "assistant", "content": "..."}]
    assert [f["intent"] for f in frames] == ["price_today"] * 4
    assert frames[1]["place"] == "Amritsar" and frames[1]["crop"] == "Potato"
    assert frames[2]["time"] == "tomorrow" and frames[2]["place"] == "Amritsar"
    assert frames[3]["place"] == "Delhi" and frames[3]["crop"] == "Potato"


def test_punjabi_and_crop_followup_swaps_the_crop():
    h = [{"role": "user", "content": "ਅੰਮ੍ਰਿਤਸਰ ਵਿੱਚ ਪਿਆਜ਼ ਦਾ ਭਾਅ?"}, {"role": "assistant", "content": "..."}]
    f = ir.understand("ਤੇ ਆਲੂ?", h, "pa")
    assert (f["intent"], f["crop"], f["place"]) == ("price_today", "Potato", "Amritsar")


def test_aur_after_a_price_gives_something_new():
    replies = _talk(["aloo ka rate kya hai", "aur?"])
    assert not chat_engine.too_similar(replies[0]["reply"], replies[1]["reply"])
    assert replies[1]["options"] is None


# ── 4. No repeats ────────────────────────────────────────────────────────────
@pytest.mark.parametrize("lang,msg", [("en", "aloo ka rate kya hai"), ("hi", "आलू का भाव क्या है?"),
                                      ("pa", "ਆਲੂ ਦਾ ਭਾਅ ਕੀ ਹੈ?")])
def test_same_question_twice_never_gets_the_same_reply(lang, msg):
    a, b, c = _talk([msg, msg, msg], lang)
    assert not chat_engine.too_similar(a["reply"], b["reply"])
    assert not chat_engine.too_similar(b["reply"], c["reply"])
    assert b.get("repeat_guard") and len(b["followups"]) == 3


# ── 5. Farmer reply style ────────────────────────────────────────────────────
STYLE = [
    ("en", "Where should I sell 10 quintal onion from Amritsar?"),
    ("hi", "अमृतसर से 10 क्विंटल प्याज कहाँ बेचूँ?"),
    ("pa", "ਅੰਮ੍ਰਿਤਸਰ ਤੋਂ 10 ਕੁਇੰਟਲ ਪਿਆਜ਼ ਕਿੱਥੇ ਵੇਚਾਂ?"),
    ("hi", "दिल्ली तक भाड़ा कितना लगेगा?"),
    ("pa", "ਆਲੂ ਦਾ ਭਾਅ ਵਧ ਰਿਹਾ ਹੈ ਜਾਂ ਘੱਟ?"),
    ("hi", "अमृतसर से प्याज दिल्ली ले जाऊं तो कितना मुनाफा?"),
]


@pytest.mark.parametrize("lang,msg", STYLE)
def test_short_answer_first_same_language_no_jargon(lang, msg):
    r = ask(msg, lang)
    lines = [l for l in r["reply"].splitlines() if l.strip()]
    assert 1 <= len(lines) <= 5, r["reply"]
    assert "₹" in lines[0] or "₹" in " ".join(lines[:2]), r["reply"]    # the number comes first
    assert 1 <= len(r["followups"]) <= 3
    if lang != "en":
        low = r["reply"].lower()
        for word in ("net profit", "freight", "spoilage", "shrinkage", "transport cost"):
            assert word not in low, (word, r["reply"])


def test_numbers_come_from_the_tools():
    r = ask("Where should I sell 10 quintal onion from Amritsar?")
    rec = next(x["result"] for x in r["tool_results"] if x["tool"] == "get_recommendations")
    best = max(rec["options"], key=lambda o: o["net_profit_per_qtl"])
    from chat_scope import fmt_inr
    assert fmt_inr(best["net_profit_per_qtl"], 2) in r["reply"]


def test_language_switch_message_switches_the_reply_language():
    r = ask("Punjabi vich gall karo", "en")
    assert r.get("switch_lang") == "pa" and r["lang"] == "pa"


# ── 6. Gemini mode: free-form questions go to the LLM with tools ─────────────
@pytest.fixture
def gemini(monkeypatch):
    monkeypatch.setenv("DEMO_MODE", "0")
    monkeypatch.setenv("SELL_ADVICE_LLM", "1")  # selling questions to the LLM (opt-in since 2026-12-03)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setattr(llm_provider, "_sdk_available", lambda module: True)
    calls = []

    def gem(messages, tools, lang, tool_fn):
        calls.append(messages[-1]["content"])
        return {"reply": f"Gemini answer {len(calls)}.", "tools_used": [], "tool_results": []}
    monkeypatch.setattr(llm_provider, "_ATTEMPTS", {"gemini": gem})
    return calls


def test_gemini_mode_free_form_goes_to_the_llm(gemini):
    r = ask("Who will win the cricket match?")
    assert r["provider"] == "gemini" and gemini
    r = ask("aloo ka rate kya hai")                    # a known question is answered from the tools
    assert r["provider"] == "offline" and "get_mandi_overview" in r["tools_used"]


def test_gemini_mode_gets_details_from_the_conversation(gemini):
    h = [{"role": "user", "content": "Where should I sell 10 quintal onion from Jalandhar?"},
         {"role": "assistant", "content": "..."}]
    ask("Delhi le jaun to kitna milega?", "en", h)
    assert "10 quintal" in gemini[-1] and "Onion" in gemini[-1] and "Jalandhar" in gemini[-1]


def test_registered_trend_and_cost_tools():
    names = [d["function"]["name"] for d in chat_engine.TOOL_DEFS]
    assert "get_price_trend" in names and "get_cost_info" in names
    assert chat_engine.TOOL_FN["get_price_trend"] is chat_engine.tool_get_price_trend
