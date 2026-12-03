"""
General farmer questions (2026-12-02), offline (DEMO_MODE=1) plus a mocked Gemini.

Bug: chat_flow asked "Which crop do you want to sell?" for EVERY question without a crop, so
"Which crops are available at Amritsar mandi?" and greetings got the same canned crop menu again
and again. Now:
  * the crop menu is only for where-to-sell / profit / cost / best-time questions;
  * "which crops / kaun si fasal / aaj ke rates / ਕਿਹੜੀਆਂ ਫ਼ਸਲਾਂ" = mandi overview (get_mandi_overview):
    every crop with price, date and source, wheat MSP, chips;
  * MSP, nearest mandi without a crop, greetings, thanks, off-topic get varied, helpful answers;
  * the repeat guard never sends the same reply twice in a row.
Live Agmarknet rows for Amritsar come from conftest.LIVE_DISTRICT_ROWS; history from tests/fixtures/history.
"""
import re

import pytest

import chat_engine
import general_chat
import llm_provider
from chat_scope import local_name
from conftest import ask
from test_real_data import real_results  # noqa: F401  (fixture)
from lang_data import LANGS, N_EXAMPLES, t

CROP_MENU = [t(lg, "ask_crop") for lg in LANGS]
TODAY = {"en": "2 Dec 2026", "hi": "2 दिसंबर 2026", "pa": "2 ਦਸੰਬਰ 2026"}


def no_crop_menu(r):
    assert r["provider"] != "flow", r["reply"]
    assert r["options"] is None and r["pending"] is None
    assert r["reply"].strip()
    assert not any(m in r["reply"] for m in CROP_MENU), r["reply"]


# ── 1. Mandi overview ────────────────────────────────────────────────────────
OVERVIEW = [
    ("Which crops are available at Amritsar mandi? Name them with price", "en", "Amritsar"),
    ("अमृतसर मंडी में कौन कौन सी फसल बिक रही है?", "hi", "Amritsar"),
    ("ਅੰਮ੍ਰਿਤਸਰ ਮੰਡੀ ਵਿੱਚ ਕਿਹੜੀਆਂ ਫ਼ਸਲਾਂ ਵਿਕ ਰਹੀਆਂ ਹਨ?", "pa", "Amritsar"),
    ("aaj ke rates batao", "en", "Amritsar"),
    ("sab fasalon ka bhaav ludhiana", "en", "Ludhiana"),
    ("Today's prices in Jalandhar", "en", "Jalandhar"),
    ("जयपुर मंडी के आज के भाव", "hi", "Jaipur"),
    ("ਲੁਧਿਆਣਾ ਮੰਡੀ ਦੇ ਅੱਜ ਦੇ ਭਾਅ", "pa", "Ludhiana"),
    ("What is selling in Delhi mandi today?", "en", "Delhi"),
    ("rates today?", "en", "Amritsar"),
    ("Price in Amritsar?", "en", "Amritsar"),
    ("Phagwara mandi rates", "en", "Phagwara"),
    ("kaun si fasal bik rahi hai chandigarh mein", "en", "Chandigarh"),
]


@pytest.mark.parametrize("msg,lang,mandi", OVERVIEW)
def test_overview_lists_prices_with_dates(msg, lang, mandi):
    r = ask(msg, lang)
    no_crop_menu(r)
    assert r["tools_used"] == ["get_mandi_overview"]
    res = r["tool_results"][0]["result"]
    assert res["mandi"] == mandi
    card = r["card"]
    assert card["type"] == "overview" and card["mandi"] == mandi
    assert "₹2,585" in r["reply"]                              # wheat MSP line, always
    for o in res["our_crops"]:                                  # every price shown with its date
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", o["date"]) and o["source"] in ("live", "last_reported")
    for row in card["rows"]:
        assert row["date_label"] and row["price_inr"]
    chips = [c["text"] for c in r["followups"]]
    assert len(chips) == 2
    other = "Jalandhar" if mandi == "Ludhiana" else "Ludhiana"
    assert chips[1] == t(lang, "fu_prices_in", mandi=local_name(other, lang))


@pytest.mark.parametrize("lang", ["en", "hi", "pa"])
def test_amritsar_overview_live_rows_first_then_last_reported(lang):
    msg = {"en": OVERVIEW[0][0], "hi": OVERVIEW[1][0], "pa": OVERVIEW[2][0]}[lang]
    r = ask(msg, lang)
    reply = r["reply"]
    # live rows (stub): our crops first, then the others; wheat from history with its date
    for price in ("₹700", "₹4,020", "₹655"):
        assert price in reply
    assert TODAY[lang] in reply
    assert {"en": "25 May 2026", "hi": "25 मई 2026", "pa": "25 ਮਈ 2026"}[lang] in reply
    assert reply.index("₹4,020") < reply.index("Cauliflower")      # our crops before the others
    assert "Cauliflower ₹2,950" in reply                            # other crops: highest price
    assert len(reply.splitlines()) <= 5                             # short: the card has the markets
    res = r["tool_results"][0]["result"]
    assert [o["crop"] for o in res["our_crops"]] == ["Potato", "Onion", "Tomato", "Wheat"]
    assert res["our_crops"][3]["source"] == "last_reported"
    assert res["top_crop"] == "Onion"
    srcs = [row["src"] for row in r["card"]["rows"]]
    assert srcs == ["live", "live", "live", "last", "msp"]
    assert r["followups"][0]["text"] == t(lang, "fu_where_crop", crop=local_name("Onion", lang))


def test_overview_without_live_rows_says_so_and_uses_history():
    r = ask("Today's prices in Ludhiana")
    assert "(last 31 Jul 2026)" in r["reply"]                  # no trade today: each price with its date
    res = r["tool_results"][0]["result"]
    wheat = next(o for o in res["our_crops"] if o["crop"] == "Wheat")
    assert wheat["source"] == "last_reported" and wheat["date"] == "2026-07-31"
    assert r["card"]["live_note"]


def test_overview_mandi_comes_from_the_conversation():
    h = [{"role": "user", "content": "Where should I sell 10 quintal onion from Jalandhar?"},
         {"role": "assistant", "content": "**Onion from Jalandhar** ..."}]
    r = ask("kaun kaun si fasal bik rahi hai?", "en", h)
    assert r["tool_results"][0]["args"] == {"mandi": "Jalandhar"}


COSTLY = [("Which crop is costly today?", "en"), ("सबसे महंगी फसल कौन सी है?", "hi"),
          ("ਸਭ ਤੋਂ ਮਹਿੰਗੀ ਫ਼ਸਲ ਕਿਹੜੀ ਹੈ?", "pa")]


@pytest.mark.parametrize("msg,lang", COSTLY)
def test_costly_crop_leads_with_the_highest_price(msg, lang):
    r = ask(msg, lang)
    no_crop_menu(r)
    assert r["tools_used"] == ["get_mandi_overview"]
    first_lines = r["reply"].splitlines()[:2]
    assert any("⬆️" in l and "₹4,020" in l for l in first_lines), r["reply"]


# ── 2. MSP, nearest mandi, greetings, thanks, off-topic ─────────────────────
MSP = [("What is MSP?", "en", "₹2,585"), ("wheat ka MSP kitna hai", "en", "₹2,585"),
       ("गेहूं का एमएसपी कितना है?", "hi", "₹2,585"), ("ਕਣਕ ਦਾ MSP ਕਿੰਨਾ ਹੈ?", "pa", "₹2,585"),
       ("Is there MSP for onion?", "en", "Onion has no MSP")]


@pytest.mark.parametrize("msg,lang,words", MSP)
def test_msp_questions(msg, lang, words):
    r = ask(msg, lang)
    no_crop_menu(r)
    assert words in r["reply"]
    assert r["followups"]


NEAREST = [("Which is the nearest mandi?", "en"), ("najdeek mandi kaun si hai", "en"),
           ("नज़दीकी मंडी कौन सी है?", "hi"), ("ਨੇੜੇ ਦੀ ਮੰਡੀ ਕਿਹੜੀ ਹੈ?", "pa")]


@pytest.mark.parametrize("msg,lang", NEAREST)
def test_nearest_mandi_without_a_crop(msg, lang):
    r = ask(msg, lang)
    no_crop_menu(r)
    assert re.search(r"\d+ " + re.escape(t(lang, "km_u")), r["reply"]), r["reply"]
    assert len(r["followups"]) == 3                          # "Nearest mandi for <crop>?" chips


GENERAL = [("hello", "en"), ("नमस्ते", "hi"), ("ਸਤ ਸ੍ਰੀ ਅਕਾਲ", "pa"), ("thank you", "en"), ("धन्यवाद", "hi"),
           ("ਧੰਨਵਾਦ ਜੀ", "pa"), ("what can you do?", "en"), ("Who will win the cricket match?", "en"),
           ("मुझे एक चुटकुला सुनाओ", "hi"), ("ਮੌਸਮ ਕਿਹੋ ਜਿਹਾ ਰਹੇਗਾ?", "pa")]


@pytest.mark.parametrize("msg,lang", GENERAL)
def test_general_messages_get_capabilities_and_example_chips(msg, lang):
    r = ask(msg, lang)
    no_crop_menu(r)
    chips = [c["text"] for c in r["followups"]]
    assert len(chips) == 3                                   # 3 example questions as chips, always
    off_topic = msg in ("मुझे एक चुटकुला सुनाओ", "ਮੌਸਮ ਕਿਹੋ ਜਿਹਾ ਰਹੇਗਾ?")
    if off_topic:   # an honest, specific answer (weather: IMD / KVK) instead of the capability list
        assert t(lang, "cap_list").split("\n")[0] not in r["reply"]
        return
    assert t(lang, "cap_try") in r["reply"]
    thanks = msg in ("thank you", "धन्यवाद", "ਧੰਨਵਾਦ ਜੀ")
    assert (t(lang, "cap_list").split("\n")[0] in r["reply"]) != thanks    # thanks: short answer
    assert [l[2:] for l in r["reply"].splitlines() if l.startswith("• ")] == chips   # same order as shown


def test_general_kinds_have_their_own_opener():
    assert "Namaste" in ask("hello")["reply"]
    assert "welcome" in ask("thanks")["reply"]
    assert "jokes" in ask("tell me a joke")["reply"]
    assert "IMD" in ask("will it rain tomorrow?")["reply"]


@pytest.mark.parametrize("lang", ["en", "hi", "pa"])
@pytest.mark.parametrize("i", range(N_EXAMPLES))
def test_every_example_question_gets_a_real_answer(lang, i):
    r = ask(t(lang, f"ex_{i}"), lang)
    no_crop_menu(r)
    assert r["tools_used"] or "₹2,585" in r["reply"], r["reply"]


# ── 3. The crop menu is still there for where-to-sell / profit / cost / best time ──
@pytest.mark.parametrize("msg,lang", [("Where should I sell?", "en"), ("मुनाफा कितना होगा?", "hi"),
                                      ("ਕਦੋਂ ਵੇਚਾਂ?", "pa")])
def test_crop_menu_only_for_crop_questions(msg, lang):
    r = ask(msg, lang)
    assert r["provider"] == "flow" and r["options"]["slot"] == "crop"


def test_cost_without_crop_answers_freight_per_quintal():
    r = ask("kharcha kitna lagega")
    no_crop_menu(r)
    assert "get_cost_info" in r["tools_used"] and "₹" in r["reply"]


# ── 4. Repeat guard ──────────────────────────────────────────────────────────
def test_too_similar():
    assert chat_engine.too_similar("Which crop?", "which  crop?")
    assert chat_engine.too_similar("**Onion** ₹4,020 today at Rayya", "Onion ₹4,020 today at Rayya.")
    assert not chat_engine.too_similar("Onion ₹4,020 today", "Onion ₹4,100 today")   # new number = new info
    assert not chat_engine.too_similar("Hello there", "Today's prices in Amritsar are below")


def _talk(script, lang="en"):
    h, pending, replies = [], None, []
    for msg in script:
        r = ask(msg, lang, h, pending=pending)
        pending = r.get("pending")
        h = (h + [{"role": "user", "content": msg}, {"role": "assistant", "content": r["reply"]}])[-10:]
        replies.append(r)
    return replies


SCRIPT = {
    "en": ["hello", "Which crops are available at Amritsar mandi? Name them with price",
           "Which crops are available at Amritsar mandi? Name them with price", "tell me a joke", "tell me a joke",
           "Where should I sell?", "Where should I sell?", "Where should I sell?", "thanks", "thanks"],
    "hi": ["नमस्ते", "अमृतसर मंडी में कौन कौन सी फसल बिक रही है?", "अमृतसर मंडी में कौन कौन सी फसल बिक रही है?",
           "मौसम कैसा है?", "मौसम कैसा है?", "कहाँ बेचूँ?", "कहाँ बेचूँ?", "कहाँ बेचूँ?", "धन्यवाद", "धन्यवाद"],
    "pa": ["ਸਤ ਸ੍ਰੀ ਅਕਾਲ", "ਅੰਮ੍ਰਿਤਸਰ ਮੰਡੀ ਵਿੱਚ ਕਿਹੜੀਆਂ ਫ਼ਸਲਾਂ ਵਿਕ ਰਹੀਆਂ ਹਨ?",
           "ਅੰਮ੍ਰਿਤਸਰ ਮੰਡੀ ਵਿੱਚ ਕਿਹੜੀਆਂ ਫ਼ਸਲਾਂ ਵਿਕ ਰਹੀਆਂ ਹਨ?", "ਮੌਸਮ ਕਿਹੋ ਜਿਹਾ ਹੈ?", "ਮੌਸਮ ਕਿਹੋ ਜਿਹਾ ਹੈ?",
           "ਕਿੱਥੇ ਵੇਚਾਂ?", "ਕਿੱਥੇ ਵੇਚਾਂ?", "ਕਿੱਥੇ ਵੇਚਾਂ?", "ਧੰਨਵਾਦ", "ਧੰਨਵਾਦ"],
}


@pytest.mark.parametrize("lang", ["en", "hi", "pa"])
def test_ten_turns_never_repeat_a_reply(lang):
    replies = _talk(SCRIPT[lang], lang)
    assert len(replies) == 10
    for a, b in zip(replies, replies[1:]):
        assert not chat_engine.too_similar(a["reply"], b["reply"]), (a["reply"], b["reply"])
    assert replies[1]["tools_used"] == ["get_mandi_overview"]
    assert replies[2].get("repeat_guard")                     # same question again: what else I can do
    assert t(lang, "rp_same", line="").split("{")[0][:12] in replies[2]["reply"]
    assert len(replies[2]["followups"]) == 3
    menus = sum(1 for r in replies if r["provider"] == "flow")
    assert menus <= 2                                         # never the crop menu again and again


def test_same_greeting_twice_rotates_the_examples():
    r1 = ask("hello")
    h = [{"role": "user", "content": "hello"}, {"role": "assistant", "content": r1["reply"]}]
    r2 = ask("hello", "en", h)
    assert r1["reply"] != r2["reply"]
    assert {c["text"] for c in r1["followups"]}.isdisjoint({c["text"] for c in r2["followups"]})


@pytest.mark.parametrize("kind", ["greeting", "thanks", "general"])
def test_capability_reply_is_not_used_as_context(kind):
    import offline_bot
    for lang in LANGS:
        reply, _ = general_chat.capability_reply(kind, lang, [])
        h = [{"role": "user", "content": "hello"}, {"role": "assistant", "content": reply}]
        p = offline_bot.parse("Where to sell?", h)
        assert p["crop"] is None and p["quantity_qtl"] is None and p["origin_mandi"] is None


# ── 5. Gemini mode (mocked provider; the real tools run) ─────────────────────
@pytest.fixture
def gemini(monkeypatch):
    monkeypatch.setenv("DEMO_MODE", "0")
    monkeypatch.setenv("SELL_ADVICE_LLM", "1")  # selling questions to the LLM (opt-in since 2026-12-03)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setattr(llm_provider, "_sdk_available", lambda module: True)
    attempts = {}
    monkeypatch.setattr(llm_provider, "_ATTEMPTS", attempts)
    return attempts


def _gemini_overview(messages, tools, lang, tool_fn):
    hint = messages[-1]["content"]
    m = re.search(r"get_mandi_overview\(mandi=(\w+)\)", hint)
    assert m, hint
    out = llm_provider.execute_tool("get_mandi_overview", {"mandi": m.group(1)}, tool_fn)
    onion = next(o for o in out["our_crops"] if o["crop"] == "Onion")
    return {"reply": f"At {out['mandi']}: Onion ₹{onion['price_rs_qtl']:,.0f}/qtl ({onion['date']}).\n"
                     + t(lang, "disclaimer"),
            "tools_used": ["get_mandi_overview"],
            "tool_results": [{"tool": "get_mandi_overview", "args": {"mandi": m.group(1)}, "result": out}]}


@pytest.mark.parametrize("msg,lang", [OVERVIEW[0][:2], OVERVIEW[1][:2], OVERVIEW[2][:2]])
def test_gemini_mode_overview_is_answered_from_the_tool(gemini, msg, lang):
    # A known question is answered straight from get_mandi_overview, in Gemini mode too: no LLM call,
    # every number from the tool, no forecast note.
    gemini["gemini"] = _gemini_overview
    r = ask(msg, lang)
    no_crop_menu(r)
    assert r["tools_used"] == ["get_mandi_overview"]
    assert "4,020" in r["reply"] and r["card"]["type"] == "overview"
    assert t(lang, "disclaimer") not in r["reply"]          # reported prices are not a forecast


def test_gemini_overview_without_the_tool_is_replaced(gemini):
    gemini["gemini"] = lambda m, tl, lang, fn: {"reply": "Onion is about ₹9,999 in Amritsar.",
                                                "tools_used": [], "tool_results": []}
    r = ask(OVERVIEW[0][0])
    assert "9,999" not in r["reply"] and "₹4,020" in r["reply"]
    assert r["tools_used"] == ["get_mandi_overview"]


def test_gemini_mode_general_questions_reach_the_llm(gemini):
    calls = []

    def gem(messages, tools, lang, tool_fn):
        calls.append(messages[-1]["content"])
        return {"reply": f"Gemini answer {len(calls)}: I help with mandi prices.", "tools_used": [],
                "tool_results": []}
    gemini["gemini"] = gem
    for msg in ("hello", "Who will win the cricket match?", "what can you do?"):
        r = ask(msg)
        no_crop_menu(r)
        assert r["provider"] == "gemini"
        assert len(r["followups"]) == 3
    assert len(calls) == 3


def test_gemini_mode_repeated_crop_menu_goes_to_the_llm(gemini):
    gemini["gemini"] = lambda m, tl, lang, fn: {
        "reply": "Which crop are you selling: potato, onion, tomato or wheat? And from which mandi?",
        "tools_used": [], "tool_results": []}
    r1 = ask("Where should I sell?")
    assert r1["provider"] == "flow"
    h = [{"role": "user", "content": "Where should I sell?"}, {"role": "assistant", "content": r1["reply"]}]
    r2 = ask("Where should I sell?", "en", h)                 # no tap: the same menu would repeat
    assert r2["provider"] == "gemini" and r2.get("repeat_guard")
    assert not chat_engine.too_similar(r1["reply"], r2["reply"])


def test_offline_hint_is_stripped_before_the_offline_bot():
    out = llm_provider._offline([{"role": "user", "content": "hello\n[Mandi overview question: call x]"}], "en")
    assert "Namaste" in out["reply"]


def test_off_topic_after_a_crop_question_is_not_answered_as_that_question(real_results):  # noqa: F811
    # Live Gemini run: "tell me a joke" after a wheat/Ludhiana question came back as the wheat
    # fallback chain (crop and mandi taken from history). A message with no keyword and no crop /
    # mandi / quantity of its own is a general message.
    msg = "Where should I sell 10 quintal wheat from Ludhiana?"
    r1 = ask(msg)
    assert r1["tools_used"] == ["get_nearby_options"]
    h = [{"role": "user", "content": msg}, {"role": "assistant", "content": r1["reply"]}]
    for text in ("tell me a joke", "ok", "hmm"):
        r = ask(text, "en", h)
        no_crop_menu(r)
        assert r["tools_used"] == [] and r["card"] is None, r["reply"]
        assert len(r["followups"]) == 3
    r = ask("And in Delhi?", "en", h)                        # a real follow-up still uses the context
    assert r["tools_used"]


def test_gemini_reply_with_letters_from_another_script_is_replaced(gemini):
    # Seen on 2026-12-04: Gemini's Punjabi greeting had a Gujarati letter ("ਸਾથੀ"). The offline answer is used instead.
    gemini["gemini"] = lambda m, tl, lang, fn: {"reply": "ਸਤ ਸ੍ਰੀ ਅਕਾਲ ਜੀ! ਮੈਂ ਤੁਹਾਡਾ ਕਿਸਾਨ ਸਾથੀ ਹਾਂ।",
                                                "tools_used": [], "tool_results": []}
    r = ask("ਸਤ ਸ੍ਰੀ ਅਕਾਲ", "pa")
    assert r["provider"] != "gemini" and "થ" not in r["reply"] and r["reply"]
    assert not chat_engine._foreign_script(r["reply"], "pa")
