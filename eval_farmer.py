"""
eval_farmer.py
==============
Measures how AgriBot answers a small / medium Punjab farmer (2026-12-03). It only reads the bot:
nothing in the chat layer changes.

Every question in tests/farmer_questions.yaml goes through chat_engine.run_chat, and so does every
scripted multi-turn conversation (history and the open slot question are carried over like the
browser does). Each reply is checked for:

  crop_menu   the canned "Which crop do you want to sell?" menu when the question did not need it
  repeat      the same (or nearly the same) reply as the previous turn (chat_engine.too_similar)
  missing     a must_contain item not found
  must_not    a must_not item found
  error       run_chat raised an exception
  long        more than 120 words (too long to listen to)
  wrong_lang  reply not in the farmer's language (script share)
  conv        (question) its follow-up conversation ("for: <id>" in the bank) did not pass every turn,
              so a fair ask alone is never a pass

Usage:
  python3 eval_farmer.py                 # offline rule-based bot (DEMO_MODE=1), no LLM calls
  python3 eval_farmer.py --gemini        # live provider chain: Gemini -> Groq -> offline
  python3 eval_farmer.py --only A,K01    # some ids / categories only
  python3 eval_farmer.py --worst 20      # list 20 worst failures (default 15)
  python3 eval_farmer.py --gemini --rescore   # re-check saved Gemini replies after editing checks (no calls)

Writes results/eval_farmer.csv (rows of the other mode are kept, so offline and Gemini runs sit
side by side; column "mode") and prints a scorecard per category and per language.
Live mandi prices still come from Agmarknet in both modes, so numbers move from day to day.
"""

import argparse
import csv
import json
import logging
import os
import re
import sys
import time
import traceback
from collections import OrderedDict, defaultdict

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
QUESTIONS_PATH = os.path.join(BASE_DIR, "tests", "farmer_questions.yaml")
CSV_PATH = os.path.join(BASE_DIR, "results", "eval_farmer.csv")
MAX_WORDS = 120
HISTORY_SENT = 10  # the browser sends the last 10 messages

CATEGORY_NAMES = OrderedDict([
    ("A", "Today's prices"), ("B", "Compare / trend"), ("C", "Selling decision"), ("D", "Costs"),
    ("E", "Storage / time"), ("F", "Government / MSP"), ("G", "Mandi info"),
    ("H", "Conversation basics"), ("I", "Out of scope"), ("J", "Units and numbers"),
    ("K", "Multi-turn follow-ups"),
    ("L", "Trader's offer check"), ("M", "Rumour check"), ("N", "Reverse money"), ("O", "Several crops"),
    ("P", "Season / best month"), ("Q", "Distance / sharing"), ("R", "Quality / grade"),
    ("S", "Payment / paperwork"), ("T", "Voice / spelling"), ("U", "Hard numbers / units"),
    ("V", "Trust / explain"), ("W", "Emotional / safety"),
])
FLAG_WEIGHTS = {"conv": 2, "error": 10, "crop_menu": 4, "repeat": 4, "must_not": 3, "wrong_lang": 3, "missing": 2, "long": 1}
FLAG_ORDER = ["crop_menu", "repeat", "missing", "must_not", "error", "long", "wrong_lang", "conv"]


# ════════════════════════════════════════════════════════════════════════════════
#  Question bank loader (PyYAML if installed, else a reader for the file's plain subset)
# ════════════════════════════════════════════════════════════════════════════════
_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*:(\s|$)")


def _scalar(text: str):
    text = text.strip()
    if text in ("", "null", "~"):
        return None
    if text in ("true", "false"):
        return text == "true"
    if text[0] in "\"[{":
        return json.loads(text)
    try:
        return int(text)
    except ValueError:
        return text


def _mini_yaml(raw: str):
    lines = []
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        lines.append([len(line) - len(line.lstrip(" ")), stripped])

    def node(i, indent):
        if lines[i][1].startswith("- "):
            return seq(i, indent)
        return mapping(i, indent)

    def seq(i, indent):
        out = []
        while i < len(lines) and lines[i][0] == indent and lines[i][1].startswith("- "):
            rest = lines[i][1][2:].strip()
            if _KEY_RE.match(rest):
                lines[i] = [indent + 2, rest]  # "- key: v" starts a mapping one level in
                value, i = mapping(i, indent + 2)
            else:
                value, i = _scalar(rest), i + 1
            out.append(value)
        return out, i

    def mapping(i, indent):
        out = {}
        while i < len(lines) and lines[i][0] == indent and not lines[i][1].startswith("- "):
            key, _, val = lines[i][1].partition(":")
            i += 1
            if val.strip():
                out[key.strip()] = _scalar(val)
            elif i < len(lines) and (lines[i][0] > indent or
                                     (lines[i][0] == indent and lines[i][1].startswith("- "))):
                out[key.strip()], i = node(i, lines[i][0])
            else:
                out[key.strip()] = None
        return out, i

    return node(0, lines[0][0])[0] if lines else {}


def load_bank(path: str = QUESTIONS_PATH) -> dict:
    with open(path, encoding="utf-8") as f:
        raw = f.read()
    try:
        import yaml  # optional
        data = yaml.safe_load(raw)
    except ImportError:
        data = _mini_yaml(raw)
    data.setdefault("questions", [])
    data.setdefault("conversations", [])
    return data


# ════════════════════════════════════════════════════════════════════════════════
#  Checks
# ════════════════════════════════════════════════════════════════════════════════
def _words_for(kind: str) -> dict:
    """canonical -> every way we write it (synonyms + local names), from lang_data (read only)."""
    from lang_data import CROP_SYNONYMS, LOCAL_NAMES, MANDI_SYNONYMS
    src = CROP_SYNONYMS if kind == "crop" else MANDI_SYNONYMS
    out = {}
    for canon, syns in src.items():
        words = {canon.lower(), *[s.lower() for s in syns]}
        for lg in LOCAL_NAMES:
            if canon in LOCAL_NAMES[lg]:
                words.add(LOCAL_NAMES[lg][canon])
        out[canon] = sorted(words, key=len, reverse=True)
    return out


def _has_word(text_low: str, word: str) -> bool:
    if word.isascii():
        return re.search(r"(?<![a-z])" + re.escape(word) + r"(?![a-z])", text_low) is not None
    return word in text_low


def _named(text: str, kind: str) -> set:
    low = (text or "").lower()
    return {c for c, ws in _words_for(kind).items() if any(_has_word(low, w) for w in ws)}


_MONTHS = ("jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec|january|february|march|april|june|july|"
           "august|september|october|november|december|जनवरी|फ़रवरी|फरवरी|मार्च|अप्रैल|मई|जून|जुलाई|अगस्त|"
           "सितंबर|सितम्बर|अक्टूबर|अक्तूबर|नवंबर|नवम्बर|दिसंबर|दिसम्बर|ਜਨਵਰੀ|ਫ਼ਰਵਰੀ|ਫਰਵਰੀ|ਮਾਰਚ|ਅਪ੍ਰੈਲ|"
           "ਅਪਰੈਲ|ਮਈ|ਜੂਨ|ਜੁਲਾਈ|ਅਗਸਤ|ਸਤੰਬਰ|ਅਕਤੂਬਰ|ਨਵੰਬਰ|ਦਸੰਬਰ")
PATTERNS = {
    "@price": re.compile(r"(₹|rs\.?|inr)\s?\d|\d\s*(rupees?|रुपये|रुपए|रु\.|ਰੁਪਏ|ਰੁਪਈਏ)", re.I),
    "@date": re.compile(r"\b\d{1,2}\s*(?:" + _MONTHS + r")(?![a-z])|\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b|"
                        r"\b\d{4}-\d{2}-\d{2}\b", re.I),
    "@km": re.compile(r"\d[\d,.]*\s*(km|kilomet|किमी|कि\.मी\.|किलोमीटर|ਕਿ\.ਮੀ\.|ਕਿਮੀ|ਕਿਲੋਮੀਟਰ)", re.I),
    "@msp": re.compile(r"2,585|2585"),
    "@num": re.compile(r"\d"),
    "@phone": re.compile(r"(?<![\d-])(?!1800)\d{3,5}[- ]?\d{6,8}(?!\d)|(?<!\d)[6-9]\d{9}(?!\d)"),
    "@honest": re.compile(
        r"sorry|don't have|do not have|not available|no data|can only|cannot|can't|not (yet )?supported|"
        r"no information|not in my data|unable|outside|not something i|"
        r"माफ़|माफ|उपलब्ध नहीं|नहीं है|सिर्फ़|सिर्फ|केवल|नहीं बता|जानकारी नहीं|"
        r"ਮਾਫ਼|ਮਾਫ|ਉਪਲਬਧ ਨਹੀਂ|ਨਹੀਂ ਹੈ|ਸਿਰਫ਼|ਸਿਰਫ|ਨਹੀਂ ਦੱਸ|ਜਾਣਕਾਰੀ ਨਹੀਂ", re.I),
    "@referral": re.compile(
        r"\bkvk\b|krishi vigyan|kisan call|1800[- ]?180[- ]?1551|\b1551\b|agricultur\w* (department|officer|office)|"
        r"\bpau\b|punjab agricultural university|\bbank|pmfby|fasal bima|\bimd\b|meghdoot|mausam|"
        r"कृषि विज्ञान|किसान कॉल|कृषि विभाग|कृषि अधिकारी|बैंक|फसल बीमा योजना|मौसम विभाग|"
        r"ਕ੍ਰਿਸ਼ੀ ਵਿਗਿਆਨ|ਕਿਸਾਨ ਕਾਲ|ਖੇਤੀਬਾੜੀ ਵਿਭਾਗ|ਖੇਤੀਬਾੜੀ ਅਫ਼ਸਰ|ਬੈਂਕ|ਪੀਏਯੂ|ਮੌਸਮ ਵਿਭਾਗ", re.I),
}
_NO_DATA_RE = re.compile(
    r"no (live |current |recent )?(price|data|trade|rate)|not available|no recent|not enough|did not respond|"
    r"no record|कोई भाव नहीं|भाव नहीं|डेटा नहीं|डेटा अभी|उपलब्ध नहीं|पर्याप्त|"
    r"ਕੋਈ ਭਾਅ ਨਹੀਂ|ਭਾਅ ਨਹੀਂ|ਡਾਟਾ ਨਹੀਂ|ਡੇਟਾ ਨਹੀਂ|ਉਪਲਬਧ ਨਹੀਂ|ਕਾਫ਼ੀ", re.I)
_QTY_UNIT = r"\s*(?:quintals?|qtl|q\b|क्विंटल|क्वि|ਕੁਇੰਟਲ|ਕੁਇੰ)"


def _qty_re(n: str):
    return re.compile(r"(?<![\d,.])" + re.escape(n) + r"(?:\.0+)?" + _QTY_UNIT, re.I)


def is_crop_menu(res: dict) -> bool:
    return res.get("provider") == "flow" and (res.get("options") or {}).get("slot") == "crop"


def is_slot_question(res: dict) -> bool:
    return res.get("provider") == "flow" and (res.get("options") or {}).get("slot") in ("quantity", "origin")


def _is_dead_end(reply: str, res: dict) -> bool:
    if not _NO_DATA_RE.search(reply) or PATTERNS["@price"].search(reply) or res.get("options"):
        return False
    return len(_named(reply, "crop") | _named(reply, "mandi")) < 3  # no list of what IS available


def item_found(item: str, reply: str, res: dict) -> bool:
    """One must_contain / must_not item ('a|b' = any of them)."""
    for alt in str(item).split("|"):
        alt = alt.strip()
        if not alt:
            continue
        if alt in PATTERNS:
            hit = PATTERNS[alt].search(reply) is not None
        elif alt == "@mandi":
            hit = bool(_named(reply, "mandi"))
        elif alt == "@crop":
            hit = bool(_named(reply, "crop"))
        elif alt == "@crop_list":
            hit = len(_named(reply, "crop")) >= 3
        elif alt.startswith("@qty:"):
            hit = _qty_re(alt[5:]).search(reply) is not None
        elif alt == "@dead_end":
            hit = _is_dead_end(reply, res)
        elif alt == "@capability":
            import general_chat
            hit = general_chat.is_capability_text(reply)
        elif alt == "@scope":
            hit = res.get("provider") == "scope"
        elif alt.startswith("@card:"):
            hit = ((res.get("card") or {}).get("type") or "") == alt[6:]
        else:
            hit = alt.lower() in reply.lower()
        if hit:
            return True
    return False


_SCRIPTS = {"hi": re.compile(r"[ऀ-ॿ]"), "pa": re.compile(r"[਀-੿]"), "en": re.compile(r"[A-Za-z]")}


def script_shares(text: str) -> dict:
    counts = {k: len(rx.findall(text or "")) for k, rx in _SCRIPTS.items()}
    total = sum(counts.values()) or 1
    return {k: v / total for k, v in counts.items()}


def language_ok(reply: str, want: list) -> tuple:
    """(ok, share of the best wanted script). Latin market / crop names inside Indic replies are fine."""
    share = script_shares(reply)
    best = max(want, key=lambda lg: share[lg])
    if best == "en":
        ok = share["hi"] + share["pa"] <= 0.25
    else:
        other = "pa" if best == "hi" else "hi"
        ok = share[best] >= 0.30 and share[best] > share[other]
    return ok, round(share[best], 2)


def check(spec: dict, res: dict, prev_reply: str | None, lang: str, error: str | None) -> dict:
    """Flags for one reply. Returns {flags: [...], missing: [...], must_not_hits: [...], ...}."""
    from chat_engine import too_similar
    reply = (res or {}).get("reply") or ""
    flags, missing, hits = [], [], []
    if error:
        flags.append("error")
    menu = is_crop_menu(res or {})
    if menu and not spec.get("menu_ok"):
        flags.append("crop_menu")
    if prev_reply and not spec.get("repeat_ok") and too_similar(reply, prev_reply):
        flags.append("repeat")
    skip_contain = (spec.get("ask_ok") and is_slot_question(res or {})) or (menu and spec.get("menu_ok"))
    if not error and not skip_contain:
        missing = [m for m in spec.get("must_contain") or [] if not item_found(m, reply, res)]
        if missing:
            flags.append("missing")
    if not error:
        hits = [m for m in spec.get("must_not") or [] if item_found(m, reply, res)]
        if hits:
            flags.append("must_not")
    words = len(reply.split())
    if words > MAX_WORDS:
        flags.append("long")
    want = spec.get("reply_lang") or [lang]
    lang_ok, share = language_ok(reply, want) if reply else (True, 1.0)
    if not lang_ok:
        flags.append("wrong_lang")
    score = sum(FLAG_WEIGHTS[f] for f in flags if f not in ("missing", "must_not"))
    score += FLAG_WEIGHTS["missing"] * len(missing) + FLAG_WEIGHTS["must_not"] * len(hits)
    return {"flags": flags, "missing": missing, "must_not_hits": hits, "words": words,
            "script_share": share, "score": score}


# ════════════════════════════════════════════════════════════════════════════════
#  Running
# ════════════════════════════════════════════════════════════════════════════════
class Runner:
    def __init__(self, mode: str, sleep: float, verbose: bool):
        self.mode, self.sleep, self.verbose = mode, sleep, verbose
        self.n = 0

    def ask(self, text, history, lang, pending):
        """run_chat like the browser: picker language, last 10 messages, the open slot question."""
        import chat_engine
        self.n += 1
        t0 = time.time()
        res, err = {}, None
        try:
            res = chat_engine.run_chat(text, history[-HISTORY_SENT:], client_ip=f"eval-{self.mode}-{self.n}",
                                       lang=lang, pending=pending)
        except Exception as e:  # noqa: BLE001  (an exception is a finding, not a crash)
            err = f"{type(e).__name__}: {e}"
            if self.verbose:
                traceback.print_exc()
        secs = round(time.time() - t0, 1)
        if self.sleep and self.mode != "offline":
            time.sleep(self.sleep)
        return res or {}, err, secs


def _row(mode, spec, res, chk, err, secs, *, qid, conv="", turn="", text="", lang="", category=""):
    card = (res.get("card") or {}).get("type") or ""
    return OrderedDict([
        ("mode", mode), ("id", qid), ("conversation", conv), ("turn", turn), ("lang", lang),
        ("category", category), ("text", text), ("expected_behaviour", spec.get("expected_behaviour", "")),
        ("provider", res.get("provider", "")), ("pass", "yes" if not chk["flags"] else "no"),
        ("score", chk["score"]), ("flags", ";".join(chk["flags"])), ("missing", " ; ".join(chk["missing"])),
        ("must_not_hits", " ; ".join(chk["must_not_hits"])), ("words", chk["words"]),
        ("script_share", chk["script_share"]), ("card", card),
        ("options_slot", (res.get("options") or {}).get("slot", "")), ("seconds", secs),
        ("error", err or ""), ("reply", res.get("reply", "")),
    ])


def _tap_label(res: dict, want: str) -> str | None:
    for it in (res.get("options") or {}).get("items", []):
        if want.lower() in str(it.get("label", "")).lower() or want.lower() == str(it.get("key", "")).lower():
            return it["label"]
    return None


def _selected(ident: str, only: list) -> bool:
    return not only or any(ident == o or ident.startswith(o) for o in only)


def run(mode: str, only: list, sleep: float, verbose: bool, with_conversations: bool) -> list:
    bank = load_bank()
    runner = Runner(mode, sleep, verbose)
    rows = []
    questions = [q for q in bank["questions"] if _selected(q["id"], only) or _selected(q["category"], only)]
    for i, q in enumerate(questions, 1):
        res, err, secs = runner.ask(q["text"], [], q["lang"], None)
        chk = check(q, res, None, q["lang"], err)
        rows.append(_row(mode, q, res, chk, err, secs, qid=q["id"], text=q["text"], lang=q["lang"],
                         category=q["category"]))
        _progress(i, len(questions), q["id"], res, chk)
    if not with_conversations:
        return rows
    convs = [c for c in bank["conversations"] if _selected(c["id"], only) or _selected("K", only)
             or (c.get("for") and (_selected(c["for"], only) or _selected(c["for"][0], only)))]
    for c in convs:
        history, pending, prev, last_res = [], None, None, {}
        for k, turn in enumerate(c["turns"], 1):
            text = turn.get("text")
            note = ""
            if turn.get("tap"):
                text = _tap_label(last_res, turn["tap"])
                if not text:  # no such button: the farmer types the word instead
                    text, note = turn["tap"], " (no button to tap, typed)"
            res, err, secs = runner.ask(text, history, c["lang"], pending)
            chk = check(turn, res, prev, c["lang"], err)
            shown = ("[tap] " if turn.get("tap") and not note else "") + text + note
            rows.append(_row(mode, turn, res, chk, err, secs, qid=f"{c['id']}.{k}", conv=c["id"], turn=k,
                             text=shown, lang=c["lang"], category="K"))
            _progress(k, len(c["turns"]), f"{c['id']}.{k}", res, chk)
            reply = res.get("reply") or ""
            history += [{"role": "user", "content": text}, {"role": "assistant", "content": reply}]
            pending, prev, last_res = res.get("pending"), reply, res
    return link_conversations(rows, bank)


def rescore(mode: str, path: str = CSV_PATH) -> list:
    """Check the saved replies of one mode again (after editing checks or the bank), with no bot calls."""
    bank = load_bank()
    specs = {q["id"]: (q, q["lang"]) for q in bank["questions"]}
    for c in bank["conversations"]:
        for k, turn in enumerate(c["turns"], 1):
            specs[f"{c['id']}.{k}"] = (turn, c["lang"])
    with open(path, encoding="utf-8", newline="") as f:
        saved = [r for r in csv.DictReader(f) if r.get("mode") == mode]
    rows, prev = [], {}
    for r in saved:
        if r["id"] not in specs:
            continue
        spec, lang = specs[r["id"]]
        res = {"reply": r["reply"], "provider": r["provider"],
               "options": {"slot": r["options_slot"]} if r["options_slot"] else None,
               "card": {"type": r["card"]} if r["card"] else None}
        chk = check(spec, res, prev.get(r["conversation"]) if r["conversation"] else None, lang, r["error"] or None)
        rows.append(_row(mode, spec, res, chk, r["error"] or None, r["seconds"], qid=r["id"], conv=r["conversation"],
                         turn=r["turn"], text=r["text"], lang=lang, category=r["category"]))
        if r["conversation"]:
            prev[r["conversation"]] = r["reply"]
    return link_conversations(rows, bank)


def link_conversations(rows: list, bank: dict) -> list:
    """A question with a follow-up conversation ("for": its id) passes only if every turn of it passed."""
    convs_for = defaultdict(list)
    for c in bank["conversations"]:
        if c.get("for"):
            convs_for[c["for"]].append(c["id"])
    turns = defaultdict(list)
    for r in rows:
        if r["conversation"]:
            turns[r["conversation"]].append(r)
    for r in rows:
        if r["conversation"] or r["id"] not in convs_for:
            continue
        ran = [t for cid in convs_for[r["id"]] for t in turns.get(cid, [])]
        if not ran or any(t["pass"] != "yes" for t in ran):
            flags = [f for f in r["flags"].split(";") if f] + ["conv"]
            r["flags"], r["pass"] = ";".join(flags), "no"
            r["score"] = int(r["score"]) + FLAG_WEIGHTS["conv"]
    return rows


def _progress(i, n, ident, res, chk):
    mark = "ok " if not chk["flags"] else "XX "
    print(f"  {mark}{ident:<7} {res.get('provider', '-'):<8} {','.join(chk['flags'])}", flush=True)


# ════════════════════════════════════════════════════════════════════════════════
#  Output
# ════════════════════════════════════════════════════════════════════════════════
def write_csv(rows: list, mode: str, path: str = CSV_PATH):
    """Replace this mode's rows, keep the other mode's (offline and Gemini side by side)."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    kept = []
    if os.path.exists(path):
        with open(path, encoding="utf-8", newline="") as f:
            kept = [r for r in csv.DictReader(f) if r.get("mode") != mode]
    fields = list(rows[0].keys()) if rows else []
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in kept + rows:
            w.writerow({k: r.get(k, "") for k in fields})


def _table(title: str, groups: "OrderedDict[str, list]") -> str:
    head = f"{title:<26}{'n':>4}{'pass':>6}{'pass%':>7}" + "".join(f"{f:>11}" for f in FLAG_ORDER)
    lines = [head, "-" * len(head)]
    for name, rs in groups.items():
        if not rs:
            continue
        ok = sum(1 for r in rs if r["pass"] == "yes")
        counts = [sum(1 for r in rs if f in r["flags"].split(";")) for f in FLAG_ORDER]
        lines.append(f"{name[:26]:<26}{len(rs):>4}{ok:>6}{100 * ok / len(rs):>6.0f}%" +
                     "".join(f"{c:>11}" for c in counts))
    return "\n".join(lines)


def scorecard(rows: list, mode: str) -> str:
    out = [f"\nAgriBot farmer eval  |  mode: {mode}  |  {len(rows)} replies  |  "
           f"{time.strftime('%Y-%m-%d %H:%M')}"]
    by_cat = OrderedDict((f"{c} {n}", [r for r in rows if r["category"] == c]) for c, n in CATEGORY_NAMES.items())
    by_cat["ALL"] = rows
    out += ["", _table("Category", by_cat)]
    by_lang = OrderedDict((lg, [r for r in rows if r["lang"] == lg]) for lg in ("en", "hi", "pa"))
    out += ["", _table("Language", by_lang)]
    providers = defaultdict(int)
    for r in rows:
        providers[r["provider"] or "-"] += 1
    out += ["", "Answered by: " + ", ".join(f"{p} {n}" for p, n in sorted(providers.items(), key=lambda x: -x[1]))]
    convs = OrderedDict()
    for r in rows:
        if r["conversation"]:
            convs.setdefault(r["conversation"], []).append(r)
    if convs:
        out += ["", "Conversations (turns passed):"]
        for cid, rs in convs.items():
            marks = "".join("." if r["pass"] == "yes" else "x" for r in rs)
            out.append(f"  {cid}  {sum(r['pass'] == 'yes' for r in rs)}/{len(rs)}  {marks}")
    return "\n".join(out)


def worst(rows: list, n: int) -> list:
    """Highest score first; among equal scores, take categories in turn so one kind does not fill the list."""
    failed = sorted((r for r in rows if r["pass"] == "no"), key=lambda r: (-int(r["score"]), r["id"]))
    picked, by_score = [], OrderedDict()
    for r in failed:
        by_score.setdefault(int(r["score"]), []).append(r)
    for _, group in by_score.items():
        buckets = OrderedDict()
        for r in group:
            buckets.setdefault(r["category"], []).append(r)
        while any(buckets.values()) and len(picked) < n:
            for cat in list(buckets):
                if buckets[cat] and len(picked) < n:
                    picked.append(buckets[cat].pop(0))
        if len(picked) >= n:
            break
    return picked


def print_worst(rows: list, n: int, width: int = 700):
    print(f"\n{n} worst failures (score = weighted flags):")
    for i, r in enumerate(worst(rows, n), 1):
        detail = []
        if r["missing"]:
            detail.append(f"missing: {r['missing']}")
        if r["must_not_hits"]:
            detail.append(f"must_not: {r['must_not_hits']}")
        if r["error"]:
            detail.append(f"error: {r['error']}")
        reply = r["reply"] if len(r["reply"]) <= width else r["reply"][:width] + " …"
        print(f"\n#{i} {r['id']} [{r['lang']}] score {r['score']}  flags: {r['flags']}  provider: {r['provider']}")
        print(f"   Q: {r['text']}")
        print(f"   expected: {r['expected_behaviour']}")
        if detail:
            print("   " + " | ".join(detail))
        print("   reply: " + reply.replace("\n", "\n          "))


def main(argv=None):
    ap = argparse.ArgumentParser(description="Run the farmer question bank through AgriBot and score the replies.")
    ap.add_argument("--gemini", action="store_true", help="live provider chain (Gemini -> Groq -> offline)")
    ap.add_argument("--only", default="", help="comma list of ids or id prefixes / categories, e.g. A,C03,K01")
    ap.add_argument("--no-conversations", action="store_true", help="skip the multi-turn conversations")
    ap.add_argument("--sleep", type=float, default=2.0, help="seconds between live calls (default 2)")
    ap.add_argument("--worst", type=int, default=15, help="how many worst failures to print (default 15)")
    ap.add_argument("--csv", default=CSV_PATH, help="output CSV (default results/eval_farmer.csv)")
    ap.add_argument("--verbose", action="store_true", help="show chat logs and tracebacks")
    ap.add_argument("--rescore", action="store_true",
                    help="re-check the replies already saved in the CSV for this mode (no bot calls)")
    args = ap.parse_args(argv)

    sys.path.insert(0, BASE_DIR)
    import chat_engine  # noqa: F401  (loads .env first; DEMO_MODE below wins for this process)
    import llm_provider
    mode = "gemini" if args.gemini else "offline"
    if args.rescore:
        rows = rescore(mode, args.csv)
        write_csv(rows, mode, args.csv)
        print(scorecard(rows, mode) + "\n(re-scored from saved replies)")
        print_worst(rows, args.worst)
        return 0
    os.environ["DEMO_MODE"] = "0" if args.gemini else "1"
    if not args.verbose:
        logging.getLogger().setLevel(logging.ERROR)
        for h in logging.getLogger().handlers:
            h.setLevel(logging.ERROR)
    chain = llm_provider.configured_providers()
    print(f"Mode: {mode}   provider chain: {' -> '.join(chain)}")
    if args.gemini and "gemini" not in chain:
        print("WARNING: GEMINI_API_KEY or google-genai missing; the chain starts at", chain[0])

    only = [o.strip() for o in args.only.split(",") if o.strip()]
    rows = run(mode, only, args.sleep, args.verbose, not args.no_conversations)
    write_csv(rows, mode, args.csv)
    print(scorecard(rows, mode))
    print_worst(rows, args.worst)
    print(f"\nCSV: {os.path.relpath(args.csv, BASE_DIR)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
