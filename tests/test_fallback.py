"""
Provider fallback chain (Gemini -> Groq -> offline) with mocked providers, and
cards when optional result CSVs are missing.
"""
import time

import pytest

import llm_provider
from conftest import ask
from llm_provider import ProviderError

MSG = "Where should I sell 10 quintal onion from Amritsar?"


@pytest.fixture
def providers(monkeypatch):
    """Both LLM keys 'set' (fake), SDKs 'installed'; attempts are replaced per test."""
    monkeypatch.setenv("DEMO_MODE", "0")
    monkeypatch.setenv("SELL_ADVICE_LLM", "1")  # selling questions to the LLM (opt-in since 2026-12-03)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setattr(llm_provider, "_sdk_available", lambda module: True)
    calls = {"gemini": 0, "groq": 0}
    attempts = {}
    monkeypatch.setattr(llm_provider, "_ATTEMPTS", attempts)

    def install(gemini, groq):
        def wrap(name, fn):
            def attempt(*args):
                calls[name] += 1
                return fn(*args)
            return attempt
        attempts["gemini"] = wrap("gemini", gemini)
        attempts["groq"] = wrap("groq", groq)
        return calls
    return install


def fail(msg="503 overloaded", retryable=True):
    def attempt(messages, tools, lang, tool_fn):
        raise ProviderError(msg, retryable=retryable)
    return attempt


def groq_with_tools(messages, tools, lang, tool_fn):
    """A fake Groq that really calls get_recommendations (as the model would) and writes
    a reply with a WRONG number, to show the card never uses LLM text."""
    args = {"crop": "Onion", "origin_mandi": "Amritsar"}
    out = llm_provider.execute_tool("get_recommendations", args, tool_fn)
    return {"reply": "Sell in Jaipur, profit ₹99,999/qtl.", "tools_used": ["get_recommendations"],
            "tool_results": [{"tool": "get_recommendations", "args": args, "result": out}]}


def test_chain_order_with_keys(providers):
    providers(fail(), fail())
    assert llm_provider.configured_providers() == ["gemini", "groq", "offline"]


def test_gemini_fails_groq_answers(providers):
    calls = providers(fail(), groq_with_tools)
    r = ask(MSG)
    assert r["provider"] == "groq"
    assert calls == {"gemini": 2, "groq": 1}          # 1 try + 1 retry, then Groq
    assert llm_provider.health()["recent_errors"]["gemini"] == "503 overloaded"
    card = r["card"]
    assert card["best"]["mandi"] == "Jaipur"
    assert card["best"]["net_profit_per_qtl"] == 1716.9   # from tool JSON, not the LLM's 99,999
    assert "99,999" not in card["summary"]


def test_gemini_and_groq_fail_offline_answers(providers):
    calls = providers(fail(), fail("groq down"))
    r = ask(MSG, "hi")
    assert r["provider"] == "offline"
    assert calls == {"gemini": 2, "groq": 2}
    assert "जयपुर" in r["reply"]
    assert r["card"]["best"]["mandi"] == "Jaipur"


def test_non_retryable_error_is_not_retried(providers):
    calls = providers(fail("bad key", retryable=False), fail("bad key", retryable=False))
    r = ask(MSG)
    assert r["provider"] == "offline"
    assert calls == {"gemini": 1, "groq": 1}


def test_unexpected_crash_falls_through(providers):
    def crash(*a):
        raise RuntimeError("SDK bug")
    calls = providers(crash, groq_with_tools)
    assert ask(MSG)["provider"] == "groq"
    assert calls["gemini"] == 2


def test_timeout_falls_back(providers, monkeypatch):
    monkeypatch.setattr(llm_provider, "PROVIDER_TIMEOUT_S", 0.2)

    def slow(*a):
        time.sleep(1)
        return {"reply": "too late", "tools_used": [], "tool_results": []}
    providers(slow, slow)
    t0 = time.time()
    r = ask(MSG)
    assert r["provider"] == "offline"
    assert time.time() - t0 < 3
    assert "timed out" in llm_provider.health()["recent_errors"]["gemini"]


def test_no_keys_means_offline_only(monkeypatch):
    monkeypatch.setenv("DEMO_MODE", "0")
    monkeypatch.setenv("SELL_ADVICE_LLM", "1")  # selling questions to the LLM (opt-in since 2026-12-03)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    assert llm_provider.configured_providers() == ["offline"]
    assert ask(MSG)["provider"] == "offline"


def test_demo_mode_forces_offline(providers, monkeypatch):
    calls = providers(fail(), fail())
    monkeypatch.setenv("DEMO_MODE", "1")
    assert ask(MSG)["provider"] == "offline"
    assert calls == {"gemini": 0, "groq": 0}


# ── Missing optional CSVs: hide the row, never error ─────────────────────────
def test_card_without_best_time_csv(results_without):
    results_without("table_best_time_to_sell.csv")
    r = ask(MSG)
    card = r["card"]
    assert card is not None
    assert "best_time" not in card
    assert "local" in card
    assert card["best"]["mandi"] == "Jaipur"


def test_card_without_multi_mandi_csv(results_without):
    results_without("table_multi_mandi_comparison.csv")
    card = ask(MSG)["card"]
    assert "local" not in card
    assert "best_time" in card


def test_card_without_both_optional_csvs(results_without):
    results_without("table_best_time_to_sell.csv", "table_multi_mandi_comparison.csv")
    for lang in ("en", "hi", "pa"):
        r = ask(MSG, lang)
        card = r["card"]
        assert "best_time" not in card and "local" not in card
        assert len(card["comparison"]) == 3
        assert card["summary"]
    # a forecast question still gets a card, focused on the mandi asked about
    r = ask("onion price in Delhi")
    assert "get_price_forecast" in r["tools_used"]
    assert r["card"]["focus"]["mandi"] == "Delhi"


def test_no_recommendation_csv_means_no_card_but_a_reply(results_without):
    results_without("arbitrage_recommendation_latest.csv", "table_best_time_to_sell.csv",
                    "table_multi_mandi_comparison.csv")
    r = ask(MSG)
    assert r["card"] is None or r["card"]["type"] == "nearby"   # no recommendation card without its CSV
    assert r["reply"].strip()
    r = ask("form", form={"crop": "Onion", "quantity_qtl": 5, "origin_mandi": "Amritsar"})
    assert r["card"] is None and r["reply"].strip()
