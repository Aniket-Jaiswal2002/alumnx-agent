from decimal import Decimal

import pytest

from app.llm.base import BadOutput, LLMUnavailable, Out, ProviderError, RateLimited, Usage
from app.llm.client import LLM
from app.llm.quota import Limit, Quota
from conftest import FakeProvider, fake_groq

MSG = [{"role": "user", "content": "hi"}]


class Word(Out):
    word: str


def llm(pool, *providers, limits=None):
    return LLM(providers, Quota(pool, limits or {}), retry_delay=0)


async def rows(pool, table):
    return [dict(r) for r in await pool.fetch(f"select * from {table} order by created_at")]


async def test_success_logs_stage_tokens_and_cost(pool):
    p = FakeProvider((Word(word="ok"), Usage(8000, 7000, 200)))
    assert (await llm(pool, p).complete("answer", MSG, Word)).word == "ok"
    [call] = await rows(pool, "llm_calls")
    assert (call["stage"], call["provider"], call["status"]) == ("answer", "gemini", "ok")
    assert (call["input_tokens"], call["cached_tokens"], call["output_tokens"]) == (8000, 7000, 200)
    assert call["cost_usd"] == Decimal("0.003525")
    assert call["latency_ms"] >= 0
    assert await rows(pool, "provider_events") == []


async def test_rate_limited_twice_falls_back_once_and_records_it(pool):
    first, second = FakeProvider(RateLimited(), RateLimited()), fake_groq(Word(word="backup"))
    assert (await llm(pool, first, second).complete("answer", MSG, Word)).word == "backup"
    assert len(first.calls) == 2 and len(second.calls) == 1
    [event] = await rows(pool, "provider_events")
    assert (event["from_model"], event["to_model"], event["reason"]) == (
        "gemini-helium",
        "openai/gpt-oss-120b",
        "rate_limited",
    )


async def test_no_allowance_means_no_request_is_sent(pool):
    first, second = FakeProvider(), fake_groq(Word(word="backup"))
    limits = {"gemini-helium": Limit(rpd=0)}
    assert (await llm(pool, first, second, limits=limits).complete("answer", MSG, Word)).word == "backup"
    assert first.calls == []
    assert [e["reason"] for e in await rows(pool, "provider_events")] == ["daily_limit"]


async def test_everything_failing_raises_unavailable_and_is_recorded(pool):
    first = FakeProvider(ProviderError("down"), ProviderError("down"))
    second = fake_groq(RateLimited(), RateLimited())
    with pytest.raises(LLMUnavailable):
        await llm(pool, first, second).complete("answer", MSG, Word)
    events = await rows(pool, "provider_events")
    assert [(e["reason"], e["to_model"]) for e in events] == [("error", "openai/gpt-oss-120b"), ("rate_limited", None)]


async def test_no_providers_configured_raises_unavailable(pool):
    with pytest.raises(LLMUnavailable):
        await llm(pool).complete("answer", MSG, Word)


async def test_bad_output_is_retried_and_both_attempts_are_logged(pool):
    p = FakeProvider(BadOutput(Usage(100, 0, 50)), Word(word="ok"))
    assert (await llm(pool, p).complete("answer", MSG, Word)).word == "ok"
    calls = await rows(pool, "llm_calls")
    assert [c["status"] for c in calls] == ["failed", "ok"]
    assert calls[0]["output_tokens"] == 50 and calls[0]["cost_usd"] > 0


async def test_timeouts_and_bad_keys_are_not_retried(pool):
    first, second = FakeProvider(ProviderError("timed out", retry=False)), fake_groq(Word(word="backup"))
    await llm(pool, first, second).complete("answer", MSG, Word)
    assert len(first.calls) == 1


async def test_unexpected_exception_still_falls_back(pool):
    first, second = FakeProvider(ValueError("sdk bug")), fake_groq(Word(word="backup"))
    assert (await llm(pool, first, second).complete("answer", MSG, Word)).word == "backup"
    assert [c["status"] for c in await rows(pool, "llm_calls")] == ["failed", "ok"]
