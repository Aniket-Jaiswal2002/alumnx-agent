import asyncio
import time
from decimal import Decimal

import pytest

from app.llm.base import BadOutput, LLMUnavailable, Out, Overloaded, ProviderError, RateLimited, Usage
from app.llm.client import LLM
from app.llm.quota import Limit, Quota
from conftest import FakeProvider, fake_groq

MSG = [{"role": "user", "content": "hi"}]


class Word(Out):
    word: str


def llm(pool, *providers, limits=None, **options):
    return LLM(providers, Quota(pool, limits or {}), retry_delay=0, **options)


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


class HangingProvider(FakeProvider):
    async def complete(self, model, messages, schema):
        self.calls.append(messages)
        await asyncio.sleep(30)


async def test_a_hanging_provider_is_cut_off_skipped_for_a_while_and_its_input_counted(pool):
    first, second = HangingProvider(), fake_groq(Word(word="a"), Word(word="b"))
    model = llm(pool, first, second, call_seconds=0.1)
    started = time.monotonic()
    await model.complete("answer", MSG, Word)
    await model.complete("answer", MSG, Word)
    assert time.monotonic() - started < 1
    assert len(first.calls) == 1  # not retried, and not tried again by the next call
    assert [e["reason"] for e in await rows(pool, "provider_events")] == ["timeout", "timeout"]
    timed_out = (await rows(pool, "llm_calls"))[0]
    assert timed_out["status"] == "failed" and timed_out["input_tokens"] > 0


async def test_a_provider_is_tried_again_after_its_pause(pool):
    first = HangingProvider()
    model = llm(pool, first, call_seconds=0.05, pause_seconds=0.05)
    for _ in range(2):
        with pytest.raises(LLMUnavailable):
            await model.complete("answer", MSG, Word)
        await asyncio.sleep(0.1)
    assert len(first.calls) == 2


async def test_nothing_is_sent_after_the_deadline(pool):
    p = FakeProvider(Word(word="late"))
    with pytest.raises(LLMUnavailable):
        await llm(pool, p).complete("answer", MSG, Word, deadline=time.monotonic() - 1)
    assert p.calls == []


async def test_old_history_is_dropped_to_fit_a_small_per_minute_limit(pool):
    messages = [
        {"role": "system", "content": "s" * 4400},
        *({"role": "user", "content": f"{i}" * 4400} for i in range(4)),
        {"role": "user", "content": "the question"},
    ]
    p = fake_groq(Word(word="ok"))
    await llm(pool, p, limits={p.model: Limit(tpm=3500)}).complete("answer", messages, Word)
    sent = p.calls[0]["messages"]
    assert sent[0] == messages[0] and sent[-1] == messages[-1]
    assert sent[1:-1] == messages[3:5]  # the newest two still fit


LITE = "gemini-3.1-flash-lite"


async def test_an_overloaded_model_is_left_at_once_for_the_next_one(pool):
    first, second = FakeProvider(Overloaded("busy")), FakeProvider(Word(word="ok"), model=LITE)
    assert (await llm(pool, first, second).complete("answer", MSG, Word)).word == "ok"
    assert len(first.calls) == 1  # no second attempt while another model is waiting
    [event] = await rows(pool, "provider_events")
    assert (event["from_model"], event["to_model"], event["reason"]) == ("gemini-helium", LITE, "overloaded")


async def test_a_timeout_pauses_only_that_model_not_the_provider(pool):
    first, second = HangingProvider(), FakeProvider(Word(word="a"), model=LITE)
    assert (await llm(pool, first, second, call_seconds=0.1).complete("answer", MSG, Word)).word == "a"


async def test_a_hanging_model_is_given_less_time_when_another_can_answer(pool):
    first, second = HangingProvider(), FakeProvider(Word(word="a"), model=LITE)
    started = time.monotonic()
    await llm(pool, first, second, call_seconds=10, switch_seconds=0.1).complete("answer", MSG, Word)
    assert time.monotonic() - started < 1


async def test_keep_trying_goes_round_again_when_every_model_is_busy(pool):
    first = FakeProvider(Overloaded("busy"), Overloaded("busy"), Word(word="ok"))
    second = FakeProvider(RateLimited(), RateLimited(), RateLimited(), RateLimited(), model=LITE)
    model = llm(pool, first, second, round_delay=0.01)
    found = await model.complete("answer", MSG, Word, deadline=time.monotonic() + 5, keep_trying=True)
    assert found.word == "ok"
    assert len(await rows(pool, "provider_events")) == 2  # one line per model, not one per round


async def test_keep_trying_stops_at_the_deadline(pool):
    p = FakeProvider(*[Overloaded("busy")] * 1000)
    started = time.monotonic()
    with pytest.raises(LLMUnavailable):
        await llm(pool, p, round_delay=0.05).complete("answer", MSG, Word, deadline=started + 0.3, keep_trying=True)
    assert 0.2 < time.monotonic() - started < 2


async def test_keep_trying_does_not_wait_for_errors_that_will_not_pass(pool):
    p = FakeProvider(ProviderError("bad key", retry=False))
    with pytest.raises(LLMUnavailable):
        await llm(pool, p).complete("answer", MSG, Word, deadline=time.monotonic() + 30, keep_trying=True)
    assert len(p.calls) == 1


async def test_keep_trying_asks_a_paused_model_again_when_nothing_else_is_free(pool):
    class HangsOnce(HangingProvider):
        async def complete(self, model, messages, schema):
            if self.calls:
                return await FakeProvider.complete(self, model, messages, schema)
            return await super().complete(model, messages, schema)

    first = HangsOnce(Word(word="ok"))
    second = fake_groq(*[RateLimited()] * 10)
    model = llm(pool, first, second, call_seconds=0.1, round_delay=0.01)
    found = await model.complete("answer", MSG, Word, deadline=time.monotonic() + 5, keep_trying=True)
    assert found.word == "ok"


async def test_a_long_rate_limit_is_respected_instead_of_asking_again(pool):
    first = FakeProvider(RateLimited(retry_after=63_000))
    second = fake_groq(Word(word="a"), Word(word="b"))
    model = llm(pool, first, second)
    for _ in range(2):
        await model.complete("answer", MSG, Word)
    assert len(first.calls) == 1
    assert [e["reason"] for e in await rows(pool, "provider_events")] == ["daily_limit", "daily_limit"]


async def test_keep_trying_never_asks_a_model_that_is_blocked_for_hours(pool):
    first = FakeProvider(RateLimited(retry_after=63_000))
    second = fake_groq(RateLimited(), RateLimited(), Word(word="ok"))
    model = llm(pool, first, second, round_delay=0.01)
    found = await model.complete("answer", MSG, Word, deadline=time.monotonic() + 5, keep_trying=True)
    assert found.word == "ok" and len(first.calls) == 1


async def test_each_failed_call_says_why(pool):
    first = FakeProvider(Overloaded("busy"))
    second = fake_groq(BadOutput(Usage(1, 0, 1)), Word(word="ok"))
    await llm(pool, first, second).complete("answer", MSG, Word)
    calls = await rows(pool, "llm_calls")
    assert [(c["status"], c["error"]) for c in calls] == [("failed", "overloaded"), ("failed", "bad_output"), ("ok", None)]


async def test_a_switch_is_tied_to_its_message(pool):
    chat_id = await pool.fetchval("insert into conversations (browser_id) values (gen_random_uuid()) returning id")
    question = await pool.fetchval(
        "insert into messages (conversation_id, role, content) values ($1, 'user', 'hi') returning id", chat_id)
    model = llm(pool, FakeProvider(Overloaded("busy")), fake_groq(Word(word="ok")))
    await model.complete("answer", MSG, Word, chat_id, question)
    [event] = await rows(pool, "provider_events")
    assert event["message_id"] == question
