"""
llm_provider.py
===============
Provider chain for AgriBot:

    1. Gemini  (google-genai SDK, function calling)   GEMINI_API_KEY, GEMINI_MODEL
    2. Groq    (only if GROQ_API_KEY is set)
    3. OFFLINE (offline_bot.py, rule-based, no network)

Each provider gets a 12 s timeout and 1 retry, then the next one is tried.
DEMO_MODE=1 in .env skips straight to OFFLINE. The chat always answers.

Public entry point: chat_with_tools(messages, tools, lang)
"""

import concurrent.futures
import json
import logging
import os
import threading
import time

from chat_scope import (
    SUPPORTED_BUY_MANDIS, SUPPORTED_CROPS, SUPPORTED_MANDIS,
    add_inr_fields, canonical_crop, canonical_mandi, get_data_source, indianize_rupees,
    local_name, supported_list_text,
)
from lang_data import LANG_NAMES, norm_lang, t

# Checked on 2026-11-27 against this project's key: gemini-3.5-flash-lite supports
# function calling on the free tier and answers in ~1 s. Override with GEMINI_MODEL.
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
GROQ_MODEL = "openai/gpt-oss-120b"

PROVIDER_TIMEOUT_S = 12
PROVIDER_RETRIES = 1
MAX_TOOL_ROUNDS = 5
TEMPERATURE = 0.2

_executor = concurrent.futures.ThreadPoolExecutor(max_workers=8, thread_name_prefix="llm")
_state_lock = threading.Lock()
_last = {"provider": None, "at": None, "errors": {}}


class ProviderError(Exception):
    """Provider failed; `retryable` False means do not bother retrying (bad key, bad model)."""

    def __init__(self, msg, retryable=True):
        super().__init__(msg)
        self.retryable = retryable


# ── Configuration helpers ────────────────────────────────────────────────────
def _env(name: str) -> str:
    return (os.environ.get(name) or "").strip()


def demo_mode() -> bool:
    return _env("DEMO_MODE").lower() in ("1", "true", "yes", "on")


def gemini_model() -> str:
    return _env("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL


def _sdk_available(module: str) -> bool:
    try:
        __import__(module)
        return True
    except ImportError:
        return False


def configured_providers() -> list:
    """Providers that will be tried, in order (offline is always last)."""
    if demo_mode():
        return ["offline"]
    chain = []
    if _env("GEMINI_API_KEY") and _sdk_available("google.genai"):
        chain.append("gemini")
    if _env("GROQ_API_KEY") and _sdk_available("groq"):
        chain.append("groq")
    chain.append("offline")
    return chain


def _live_price_health() -> dict:
    """DATA_GOV_API_KEY status for /api/health: configured yes/no only, never the key."""
    return {
        "source": "Agmarknet (data.gov.in)",
        "data_gov_api_key_configured": bool(_env("DATA_GOV_API_KEY")),
    }


def health() -> dict:
    chain = configured_providers()
    with _state_lock:
        last = dict(_last)
    return {
        "status": "ok",
        "demo_mode": demo_mode(),
        "configured_providers": chain,
        "active_provider": chain[0],
        "last_provider_used": last["provider"],
        "last_provider_at": last["at"],
        "recent_errors": last["errors"],
        "gemini_model": gemini_model() if "gemini" in chain else None,
        "groq_model": GROQ_MODEL if "groq" in chain else None,
        "timeout_s": PROVIDER_TIMEOUT_S,
        "retries": PROVIDER_RETRIES,
        "data_source": get_data_source(),
        "live_prices": _live_price_health(),
        "supported": {
            "crops": SUPPORTED_CROPS,
            "buy_mandis": SUPPORTED_BUY_MANDIS,
            "sell_mandis": [m for m in SUPPORTED_MANDIS if m not in SUPPORTED_BUY_MANDIS],
        },
    }


# ── Tool execution with scope guard ──────────────────────────────────────────
def _scope_error(kind: str, value) -> dict:
    return {"error": f"{kind} '{value}' is not supported yet (no data). "
                     f"Tell the farmer politely and list what is supported:\n" + supported_list_text("en")}


ANY_COMMODITY_TOOLS = ("get_price", "compare_mandis")


def execute_tool(name: str, args: dict, tool_fn: dict) -> dict:
    """Run a tool_* function, rejecting crops/mandis outside config.py (rule 9)."""
    args = dict(args or {})
    # get_price / compare_mandis take ANY commodity in the live data and check it themselves (market_tools.py)
    if "crop" in args and name not in ANY_COMMODITY_TOOLS:
        crop = canonical_crop(args["crop"])
        if not crop:
            return _scope_error("Crop", args["crop"])
        args["crop"] = crop
    if args.get("origin_mandi"):
        m = canonical_mandi(args["origin_mandi"], SUPPORTED_BUY_MANDIS)
        if not m:
            return _scope_error("Origin mandi", args["origin_mandi"])
        args["origin_mandi"] = m
    for key in ("sell_mandi", "mandi"):
        if args.get(key):
            m = canonical_mandi(args[key])
            if not m:
                return _scope_error("Mandi", args[key])
            args[key] = m
    fn = tool_fn.get(name)
    if fn is None:
        return {"error": f"Unknown tool '{name}'"}
    try:
        return fn(**args)
    except TypeError as e:
        return {"error": f"Bad arguments for tool '{name}': {e}"}
    except Exception as e:
        logging.error(f"Error in tool '{name}': {e}")
        return {"error": f"Tool execution error: {e}"}


def _system_text(messages: list, lang: str) -> str:
    sys_parts = [m["content"] for m in messages if m.get("role") == "system"]
    extra = [
        "SUPPORTED SCOPE (only these have data; for anything else say politely it is not supported yet "
        "and list these):\n" + supported_list_text("en"),
    ]
    src = get_data_source()
    if src == "real":
        from chat_scope import excluded_scope_text
        extra.append("DATA SOURCE: forecasts, recommendations, profits and model accuracy come from REAL "
                     "Agmarknet mandi price history (data.gov.in, 2023 onwards). Never call any number demo, "
                     "fake or synthetic data. Forecasts are still estimates.")
        ex = excluded_scope_text()
        if ex:
            extra.append(ex)
    if src == "synthetic":
        extra.append("DATA SOURCE: forecasts, recommendations, profits and model accuracy come from SYNTHETIC "
                     "demo data. Say this briefly in one short line. Only get_live_price 'live' results and "
                     "get_live_sell_options live options are real (today's Agmarknet prices); label them "
                     "separately.")
    extra.append(_language_rules(norm_lang(lang)))
    return "\n\n".join(sys_parts + extra)


def _language_rules(lang: str) -> str:
    """Reply-language and number rules appended to the system prompt."""
    name = LANG_NAMES[lang]
    rules = [
        f"LANGUAGE: Reply ONLY in {name}, whatever language or script the farmer writes in "
        "(English, Hindi, Punjabi or Hinglish in Latin letters). Never mix in another language.",
        "STYLE: Simple everyday words a village farmer uses. Short sentences. At most about 8 short "
        "lines. No technical jargon. Put the answer (best mandi / profit) first.",
        "NUMBERS: Every number must come from a tool result. Write digits 0-9 only (never Devanagari or "
        "Gurmukhi digits, never number words). Never round, convert or recompute a number, except "
        "total = per-quintal value x the farmer's quantity. For rupee amounts, copy the matching "
        "'*_inr' text from the tool result exactly (Indian grouping, e.g. ₹1,25,000).",
        f"Write the closing note line in {name}: \"{t(lang, 'disclaimer')}\"",
    ]
    if lang != "en":
        names = ", ".join(f"{k} = {v}" for k, v in
                          ((n, local_name(n, lang)) for n in SUPPORTED_CROPS + SUPPORTED_MANDIS))
        rules.append(f"In the reply, write crop and mandi names in {name}: {names}. "
                     "In tool calls always use the English names.")
        if get_data_source() == "synthetic":
            rules.append(f"When the answer uses predicted / model numbers, say the demo-data line in {name}, e.g. "
                         f"\"{t(lang, 'synthetic')}\". Do NOT say it about live Agmarknet numbers.")
    return "\n".join(rules)


# ── Gemini ───────────────────────────────────────────────────────────────────
def _gemini_attempt(messages, tools, lang, tool_fn):
    from google import genai
    from google.genai import errors as genai_errors
    from google.genai import types

    client = genai.Client(
        api_key=_env("GEMINI_API_KEY"),
        http_options=types.HttpOptions(
            timeout=PROVIDER_TIMEOUT_S * 1000,
            retry_options=types.HttpRetryOptions(attempts=1),  # we do our own retry
        ),
    )
    decls = [
        types.FunctionDeclaration(
            name=t["function"]["name"],
            description=t["function"].get("description", ""),
            parameters_json_schema=t["function"].get("parameters") or {"type": "object", "properties": {}},
        )
        for t in tools
    ]
    config = types.GenerateContentConfig(
        system_instruction=_system_text(messages, lang),
        tools=[types.Tool(function_declarations=decls)],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        temperature=TEMPERATURE,
        max_output_tokens=1024,
        # Low thinking keeps the multi-round tool loop inside the 12 s budget.
        thinking_config=types.ThinkingConfig(thinking_level=_env("GEMINI_THINKING") or "LOW"),
    )
    contents = []
    for m in messages:
        if m.get("role") == "user":
            contents.append(types.Content(role="user", parts=[types.Part.from_text(text=m["content"])]))
        elif m.get("role") == "assistant" and m.get("content"):
            contents.append(types.Content(role="model", parts=[types.Part.from_text(text=m["content"])]))

    tools_used, tool_results = [], []
    for _ in range(MAX_TOOL_ROUNDS):
        try:
            resp = client.models.generate_content(model=gemini_model(), contents=contents, config=config)
        except genai_errors.ClientError as e:  # 4xx
            code = getattr(e, "code", None)
            raise ProviderError(f"Gemini {code}: {str(e)[:200]}", retryable=code in (408, 429)) from e
        except genai_errors.ServerError as e:  # 5xx
            raise ProviderError(f"Gemini {getattr(e, 'code', '')}: {str(e)[:200]}") from e

        cand = (resp.candidates or [None])[0]
        parts = (cand.content.parts if cand and cand.content and cand.content.parts else [])
        calls = [p.function_call for p in parts if getattr(p, "function_call", None)]
        logging.debug(f"[chat] gemini round -> calls={[c.name for c in calls]}")
        if not calls:
            text = (resp.text or "").strip()
            if not text:
                raise ProviderError("Gemini returned an empty reply")
            return {"reply": indianize_rupees(text), "tools_used": tools_used, "tool_results": tool_results}

        contents.append(cand.content)  # keep the model turn as-is (thought signatures)
        resp_parts = []
        for fc in calls:
            args = dict(fc.args or {})
            out = execute_tool(fc.name, args, tool_fn)
            tools_used.append(fc.name)
            tool_results.append({"tool": fc.name, "args": args, "result": out})
            resp_parts.append(types.Part.from_function_response(name=fc.name,
                                                                response={"result": add_inr_fields(out)}))
        contents.append(types.Content(role="user", parts=resp_parts))
    raise ProviderError("Gemini used too many tool rounds", retryable=False)


# ── Groq ─────────────────────────────────────────────────────────────────────
def _groq_attempt(messages, tools, lang, tool_fn):
    import groq

    client = groq.Groq(api_key=_env("GROQ_API_KEY"), timeout=PROVIDER_TIMEOUT_S, max_retries=0)
    convo = [{"role": "system", "content": _system_text(messages, lang)}]
    convo += [{"role": m["role"], "content": m["content"]}
              for m in messages if m.get("role") in ("user", "assistant")]

    tools_used, tool_results = [], []
    for _ in range(MAX_TOOL_ROUNDS):
        try:
            response = client.chat.completions.create(
                model=GROQ_MODEL, messages=convo, tools=tools, tool_choice="auto",
                max_tokens=1024, temperature=TEMPERATURE,
            )
        except groq.AuthenticationError as e:
            raise ProviderError("Groq key invalid", retryable=False) from e
        except groq.APIError as e:
            raise ProviderError(f"Groq error: {str(e)[:200]}") from e

        msg = response.choices[0].message
        if not msg.tool_calls:
            text = (msg.content or "").strip()
            if not text:
                raise ProviderError("Groq returned an empty reply")
            return {"reply": indianize_rupees(text), "tools_used": tools_used, "tool_results": tool_results}

        convo.append({
            "role": "assistant",
            "content": msg.content or "",
            "tool_calls": [{"id": tc.id, "type": "function",
                            "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                           for tc in msg.tool_calls],
        })
        for tc in msg.tool_calls:
            try:
                args = json.loads(tc.function.arguments or "{}")
            except Exception:
                args = {}
            out = execute_tool(tc.function.name, args, tool_fn)
            tools_used.append(tc.function.name)
            tool_results.append({"tool": tc.function.name, "args": args, "result": out})
            convo.append({"role": "tool", "tool_call_id": tc.id, "name": tc.function.name,
                          "content": json.dumps(add_inr_fields(out), ensure_ascii=False)})
    raise ProviderError("Groq used too many tool rounds", retryable=False)


# ── Offline ──────────────────────────────────────────────────────────────────
def _offline(messages, lang):
    import offline_bot
    users = [m for m in messages if m.get("role") == "user"]
    last = users[-1]["content"] if users else ""
    last = last.split("\n[")[0]  # drop the LLM-only hints ("[Recognised from ...]", "[Mandi overview ...]", ...)
    history = [m for m in messages if m.get("role") in ("user", "assistant")][:-1]
    out = offline_bot.answer(last, history, lang)
    return {"reply": out["reply"], "tools_used": out["tools_used"], "tool_results": out["tool_results"]}


# ── Chain ────────────────────────────────────────────────────────────────────
_ATTEMPTS = {"gemini": _gemini_attempt, "groq": _groq_attempt}


def _run_with_timeout(fn, *args):
    """Hard wall-clock cap per attempt, even if an SDK ignores its own timeout."""
    fut = _executor.submit(fn, *args)
    try:
        return fut.result(timeout=PROVIDER_TIMEOUT_S)
    except concurrent.futures.TimeoutError as e:
        fut.cancel()
        raise ProviderError(f"timed out after {PROVIDER_TIMEOUT_S}s") from e


def _record(provider, errors):
    with _state_lock:
        _last["provider"] = provider
        _last["at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        _last["errors"] = errors


def chat_with_tools(messages: list, tools: list, lang: str = "en", tool_fn: dict | None = None) -> dict:
    """
    messages : OpenAI-style list ({"role": system|user|assistant, "content": str}); last is the user turn.
    tools    : TOOL_DEFS (OpenAI/Groq JSON schema); converted per provider.
    lang     : 'en' | 'hi' | 'pa' (reply language for LLM providers).
    Returns  : {"reply", "tools_used", "tool_results", "provider"}. Never raises.
    """
    if tool_fn is None:
        from chat_engine import TOOL_FN as tool_fn

    errors = {}
    for provider in configured_providers():
        if provider == "offline":
            break
        attempt = _ATTEMPTS[provider]
        for i in range(1 + PROVIDER_RETRIES):
            t0 = time.time()
            try:
                out = _run_with_timeout(attempt, messages, tools, lang, tool_fn)
                logging.info(f"[chat] provider={provider} answered in {time.time() - t0:.1f}s "
                             f"(attempt {i + 1}) tools={out['tools_used']}")
                out["provider"] = provider
                _record(provider, errors)
                return out
            except ProviderError as e:
                errors[provider] = str(e)
                logging.warning(f"[chat] provider={provider} attempt {i + 1} failed: {e}")
                if not e.retryable:
                    break
            except Exception as e:  # unexpected SDK error: retry once, then move on
                errors[provider] = f"{type(e).__name__}: {str(e)[:200]}"
                logging.warning(f"[chat] provider={provider} attempt {i + 1} crashed: {errors[provider]}")

    try:
        out = _offline(messages, lang)
    except Exception as e:
        logging.exception(f"[chat] offline bot failed: {e}")
        out = {"reply": t(norm_lang(lang), "generic_err"),
               "tools_used": [], "tool_results": []}
    out["provider"] = "offline"
    logging.info(f"[chat] provider=offline answered tools={out['tools_used']}"
                 + (f" (fallbacks failed: {list(errors)})" if errors else ""))
    _record("offline", errors)
    return out
