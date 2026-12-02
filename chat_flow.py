"""
chat_flow.py
============
Interactive conversation for AgriBot (phase 7), in front of every provider
(Gemini, Groq and the offline bot alike):

  * Slot-filling: a where-to-sell / profit / cost question needs crop, quantity and
    origin mandi. If one is missing, the bot asks for ONE item at a time and returns
    tap-button "options" (crops with icons, 5/10/25/50 quintal + "other", supported
    origin mandis only). "When to sell?" only needs the crop. The crop menu is shown ONLY
    for these intents, and only when the farmer asked one of them (a keyword matched):
    every other or unknown question ("which crops are sold in Amritsar?", "aaj ke rates",
    MSP, greetings, off-topic) goes to the providers (Gemini -> Groq -> offline) instead.
    The open question travels as "pending" (client -> server -> client),
    so a tap or a typed answer ("25", "Ludhiana", "ਕਣਕ") continues the flow.
  * Follow-up chips: 2-3 contextual next questions after every answer, in the reply
    language, worded so that the offline parser understands them.

Pure rules, no LLM, no numbers of its own (quantity choices are button values).
Everything shown is in lang_data.py (en / hi / pa).
"""

import re

from chat_scope import (
    SUPPORTED_BUY_MANDIS, SUPPORTED_CROPS, SUPPORTED_SELL_MANDIS,
    canonical_crop, canonical_mandi, find_crops, local_name, normalize_text,
)
from lang_data import UI_STRINGS, norm_lang, t

# Intents that need crop + quantity + origin mandi before answering.
SLOT_INTENTS = ("where_to_sell", "profit", "mandi_profit", "cost")
# Intents that ask for a missing crop with the crop menu (only when the farmer asked one of them).
ASK_CROP_INTENTS = SLOT_INTENTS + ("best_time",)
# Intents that can be pending (validated when the browser sends the open question back).
CROP_INTENTS = SLOT_INTENTS + ("best_time", "forecast", "live_price", "nearby")
QTY_CHOICES = (5, 10, 25, 50)
CROP_ICONS = {"Potato": "🥔", "Onion": "🧅", "Tomato": "🍅", "Wheat": "🌾"}
MAX_QTY = 100000

_BARE_NUM_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*[.?!]?\s*$")


def _qty_ok(q):
    try:
        q = float(q)
    except (TypeError, ValueError):
        return None
    return q if 0 < q <= MAX_QTY else None


def clean_pending(pending) -> dict | None:
    """Validate the pending flow the browser sent back (never trust it)."""
    if not isinstance(pending, dict):
        return None
    intent = pending.get("intent")
    if intent not in CROP_INTENTS:
        return None
    crop = canonical_crop(pending.get("crop")) if pending.get("crop") else None
    origin = canonical_mandi(pending.get("origin_mandi"), SUPPORTED_BUY_MANDIS) if pending.get("origin_mandi") else None
    return {
        "intent": intent,
        "text": str(pending.get("text") or "")[:500],
        "crop": crop if crop in SUPPORTED_CROPS else None,
        "quantity_qtl": _qty_ok(pending.get("quantity_qtl")),
        "origin_mandi": origin,
        "ask": pending.get("ask") if pending.get("ask") in ("crop", "quantity", "origin") else None,
    }


def _options(slot: str, lang: str) -> dict:
    ui = UI_STRINGS.get(lang) or UI_STRINGS["en"]
    if slot == "crop":
        items = [{"key": c, "icon": CROP_ICONS.get(c, "🌱"), "label": f"{CROP_ICONS.get(c, '🌱')} {local_name(c, lang)}"}
                 for c in SUPPORTED_CROPS]
        return {"slot": "crop", "items": items}
    if slot == "quantity":
        items = [{"key": q, "icon": "⚖️", "label": t(lang, "qty", q=q)} for q in QTY_CHOICES]
        return {"slot": "quantity", "items": items,
                "other": {"label": ui.get("opt_other", "Other"), "placeholder": ui.get("other_placeholder", "")}}
    items = [{"key": m, "icon": "📍", "label": f"📍 {local_name(m, lang)}"} for m in SUPPORTED_BUY_MANDIS]
    return {"slot": "origin", "items": items}


def _phrase(crop, qty, origin, lang) -> str:
    """'(10 quintal Potato, from Amritsar)' in the reply language, parseable by offline_bot."""
    parts = []
    if qty:
        parts.append(t(lang, "slot_qty", q=f"{qty:g}"))
    if crop:
        parts.append(local_name(crop, lang))
    head = " ".join(parts)
    if origin:
        head = (head + ", " if head else "") + t(lang, "slot_from", origin=local_name(origin, lang))
    return f"({head})" if head else ""


def resolve(message: str, history: list | None, lang: str, pending=None) -> dict:
    """
    Decide whether the bot must ask for a missing item before answering.

    Returns {"ask": None | "crop" | "quantity" | "origin", "intent", "message", "crop",
             "quantity_qtl", "origin_mandi"} and, when asking: "reply", "options", "pending".
    "message" is what the providers should answer: the farmer's own message, or (when the
    answers came from taps) the original question plus the collected slots.
    """
    import offline_bot

    lang = norm_lang(lang)
    pend = clean_pending(pending)
    own_intent, matched = offline_bot.detect_intent(message, explicit=True)
    own = offline_bot.parse(message, [], lang)
    retry = False

    if pend and not (matched and own["crop"]):
        # Continuing an open question: the message answers it (tap or typed).
        intent = own_intent if (matched and own_intent != pend["intent"]) else pend["intent"]
        if not matched and own["sell_mandi"] and pend["intent"] in SLOT_INTENTS:
            intent = pend["intent"]
        base_text = message if (matched and own_intent != pend["intent"]) else (pend["text"] or message)
        crop = own["crop"] or pend["crop"]
        qty = own["quantity_qtl"]
        if qty is None and pend["ask"] == "quantity":
            m = _BARE_NUM_RE.match(normalize_text(message))
            qty = float(m.group(1)) if m else None
        qty = _qty_ok(qty) or pend["quantity_qtl"]
        origin = own["origin_mandi"] or pend["origin_mandi"]
        filled = {"crop": crop, "quantity": qty, "origin": origin}.get(pend["ask"]) if pend["ask"] else True
        retry = not filled
        continuing = True
    else:
        p = offline_bot.parse(message, history, lang)
        intent, crop, qty, origin = p["intent"], p["crop"], _qty_ok(p["quantity_qtl"]), p["origin_mandi"]
        base_text = message
        continuing = False

    out = {"intent": intent, "crop": crop, "quantity_qtl": qty, "origin_mandi": origin, "ask": None,
           "message": message}
    if intent == "model_info":
        return out

    ask = None
    # "Profit if I buy at 1800 and sell at 2200?": the farmer's own prices give a per-quintal
    # answer, so quantity is optional there (the origin is still asked: it sets the distance).
    prices_given = intent == "profit" and len(offline_bot.parse_prices(base_text)) >= 2
    if not crop and intent in ASK_CROP_INTENTS and (matched or continuing):
        ask = "crop"
    elif crop and intent in SLOT_INTENTS:
        if not qty and not prices_given:
            ask = "quantity"
        elif not origin:
            ask = "origin"
    elif crop and intent == "nearby" and not origin:
        ask = "origin"  # "nearest mandi" is measured from the farmer's own mandi

    if ask == "quantity" and _fallback_now(intent, crop, qty, origin, base_text):
        ask = None  # no current data at that mandi: the nearby chain answers now (quantity only adds totals)

    if ask:
        crop_name = local_name(crop, lang) if crop else ""
        q = {"crop": t(lang, "ask_crop"), "quantity": t(lang, "ask_qty", crop=crop_name),
             "origin": t(lang, "ask_origin", crop=crop_name)}[ask]
        if retry:
            q = t(lang, "ask_retry") + " " + q
        elif ask == "crop" and not matched and not continuing:
            q = t(lang, "help").split("\n")[0] + "\n" + q
        out.update({
            "ask": ask, "reply": q, "options": _options(ask, lang),
            "pending": {"intent": intent, "text": base_text[:500], "crop": crop, "quantity_qtl": qty,
                        "origin_mandi": origin, "ask": ask},
        })
        return out

    if continuing:
        phrase = _phrase(crop, qty if intent in SLOT_INTENTS + ("nearby",) else None,
                         origin if intent in SLOT_INTENTS + ("nearby",) else None, lang)
        out["message"] = (base_text + " " + phrase).strip()[:700]
    return out


def _fallback_now(intent, crop, qty, origin, text) -> bool:
    """True when the crop has no current data at the farmer's (named or known) mandi."""
    try:
        import nearest_mandi
        from chat_scope import find_mandis
        if not (origin or find_mandis(text)):
            return False
        p = {"crop": crop, "intent": intent, "origin_mandi": origin, "quantity_qtl": qty}
        return bool(nearest_mandi.fallback_center(p, text))
    except Exception:
        return False


# ── Follow-up chips ──────────────────────────────────────────────────────────
def _cost_mandi(card, tool_results) -> str:
    """A sell mandi with a route in the data, for 'Cost to <mandi>?'."""
    if card:
        if card.get("live") and card.get("predicted"):
            m = card["predicted"].get("mandi")
            if m in SUPPORTED_SELL_MANDIS:
                return m
        m = (card.get("best") or {}).get("mandi")
        if m in SUPPORTED_SELL_MANDIS:
            return m
    for tr in reversed(tool_results or []):
        res = tr.get("result") or {}
        for o in res.get("options", []) if isinstance(res, dict) else []:
            if o.get("sell_at") in SUPPORTED_SELL_MANDIS:
                return o["sell_at"]
    return SUPPORTED_SELL_MANDIS[0]


def followups(intent: str | None, lang: str, card: dict | None = None, tool_results: list | None = None,
              asked_mandi: str | None = None) -> list:
    """
    2-3 next questions for the answer just given: [{"label", "text"}], label == text
    (the chip sends exactly what it shows, so the conversation history reads naturally).
    """
    lang = norm_lang(lang)

    def chip(key, **kw):
        s = t(lang, key, **kw)
        return {"label": s, "text": s}

    cost_m = _cost_mandi(card, tool_results)
    if intent == "cost" and asked_mandi:
        other = next((m for m in SUPPORTED_SELL_MANDIS if m != asked_mandi), None)
        cost_chip = chip("fu_and_in", mandi=local_name(other, lang)) if other else chip("fu_where")
    else:
        cost_chip = chip("fu_cost", mandi=local_name(cost_m, lang))

    nearby = _nearby_result(tool_results)
    if nearby:
        return _nearby_chips(nearby, lang, chip)
    if intent == "msp":
        return [chip("fu_where_crop", crop=local_name("Wheat", lang)),
                chip("fu_today_crop", crop=local_name("Wheat", lang)),
                chip("fu_prices_in", mandi=local_name(SUPPORTED_BUY_MANDIS[0], lang))]
    overview = _overview_result(tool_results)
    if overview or intent == "mandi_overview":
        return _overview_chips(overview, lang, chip)
    if intent == "nearby":  # "nearest mandi?" without a crop: pick the crop
        return [chip("fu_nearby_crop", crop=local_name(c, lang)) for c in SUPPORTED_CROPS[:3]]
    if intent in ("where_to_sell", "mandi_profit", "profit", "cost"):
        chips = [chip("fu_wait"), cost_chip, chip("fu_today")]
    elif intent == "best_time":
        chips = [chip("fu_where"), cost_chip, chip("fu_accuracy")]
    elif intent == "forecast":
        chips = [chip("fu_today"), chip("fu_where"), chip("fu_when")]
    elif intent == "live_price":
        chips = [chip("fu_where"), chip("fu_wait"), chip("fu_accuracy")]
    elif intent == "model_info":
        chips = [chip("fu_where"), chip("fu_today")]
    else:  # help / unsupported crop or mandi: show what does work
        chips = [chip("fu_where_crop", crop=local_name(SUPPORTED_CROPS[0], lang)),
                 chip("fu_today_crop", crop=local_name(SUPPORTED_CROPS[1 % len(SUPPORTED_CROPS)], lang))]
    return chips[:3]


def _nearby_result(tool_results):
    for tr in reversed(tool_results or []):
        res = tr.get("result")
        if tr.get("tool") == "get_nearby_options" and isinstance(res, dict) and "error" not in res:
            return res
    return None


def _nearby_chips(res: dict, lang: str, chip) -> list:
    """Chips after a fallback answer: each one leads to an answer that has data (never a dead end)."""
    crop = res["crop"]
    cn = local_name(crop, lang)
    chips = []
    if res.get("nothing"):
        # tap button for the nearest thing that has data: another crop at the same mandi
        near = res.get("nearest_any")
        if near:
            chips.append(chip("fu_price_in", crop=cn, mandi=local_name(near["mandi"], lang)))
        for c in res.get("alternatives") or []:
            chips.append(chip("fu_where_from", crop=local_name(c, lang), mandi=local_name(res["mandi"], lang)))
        chips.append(chip("fu_today_crop", crop=cn))
        return chips[:3]
    best = res.get("best")
    if best:
        chips.append(chip("fu_price_in", crop=cn, mandi=local_name(best["mandi"], lang)))
    chips.append(chip("fu_today_crop", crop=cn))
    other = next((c for c in SUPPORTED_CROPS if c != crop), None)
    if other:
        chips.append(chip("fu_nearby_crop", crop=local_name(other, lang)))
    return chips[:3]


def _overview_result(tool_results):
    for tr in reversed(tool_results or []):
        res = tr.get("result")
        if tr.get("tool") == "get_mandi_overview" and isinstance(res, dict) and "error" not in res:
            return res
    return None


def _overview_chips(res: dict | None, lang: str, chip) -> list:
    """After a mandi overview: "Where to sell <top crop>?" and "Today's prices in <another mandi>"."""
    mandi = (res or {}).get("mandi") or SUPPORTED_BUY_MANDIS[0]
    top = (res or {}).get("top_crop") or SUPPORTED_CROPS[1 % len(SUPPORTED_CROPS)]
    other = "Ludhiana" if mandi != "Ludhiana" else "Jalandhar"
    if other not in SUPPORTED_BUY_MANDIS + SUPPORTED_SELL_MANDIS:
        other = next(m for m in SUPPORTED_BUY_MANDIS if m != mandi)
    return [chip("fu_where_crop", crop=local_name(top, lang)), chip("fu_prices_in", mandi=local_name(other, lang))]
