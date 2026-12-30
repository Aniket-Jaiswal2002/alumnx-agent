import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from app.llm.base import Usage
from app.llm.quota import Limit, Quota

GROQ, GEMINI = "openai/gpt-oss-120b", "gemini-helium"


def quota(pool, now=None, **limits):
    return Quota(pool, {k.replace("groq", GROQ).replace("gemini", GEMINI): v for k, v in limits.items()}, now=now)


async def seed(pool, model, n, at, status="ok", input_tokens=10, cached=0):
    await pool.executemany(
        "insert into llm_calls (stage, provider, model, status, input_tokens, cached_tokens, created_at) "
        "values ('answer', 'x', $1, $2, $3, $4, $5)",
        [(model, status, input_tokens, cached, at)] * n,
    )


async def test_the_96th_request_of_100_is_refused(pool):
    now = datetime.now(UTC)
    q = quota(pool, groq=Limit(rpd=100))
    await seed(pool, GROQ, 94, now - timedelta(hours=2))
    assert (await q.reserve(GROQ, 10)).id
    refused = await q.reserve(GROQ, 10)
    assert refused.id is None and refused.reason == "daily_limit"


async def test_daily_tokens_can_run_out_before_requests(pool):
    q = quota(pool, groq=Limit(rpd=100, tpd=200_000))
    await seed(pool, GROQ, 25, datetime.now(UTC) - timedelta(hours=2), input_tokens=7_500)
    assert (await q.reserve(GROQ, 7_500)).reason == "daily_limit"


async def test_minute_limit(pool):
    q = quota(pool, groq=Limit(rpm=10, tpm=8_000))
    assert (await q.reserve(GROQ, 7_500)).id
    assert (await q.reserve(GROQ, 7_500)).reason == "minute_limit"


async def test_failed_calls_count(pool):
    q = quota(pool, groq=Limit(rpd=100))
    await seed(pool, GROQ, 95, datetime.now(UTC) - timedelta(hours=2), status="failed")
    assert (await q.reserve(GROQ, 10)).reason == "daily_limit"


async def test_cached_tokens_are_free_on_groq_but_not_on_gemini(pool):
    at = datetime.now(UTC) - timedelta(minutes=5)
    for model in (GROQ, GEMINI):
        await seed(pool, model, 1, at, input_tokens=9_000, cached=8_900)
    q = quota(pool, groq=Limit(tpd=10_000), gemini=Limit(tpd=10_000, count_cached=True))
    assert (await q.reserve(GROQ, 1_000)).id
    assert (await q.reserve(GEMINI, 1_000)).reason == "daily_limit"


async def test_simultaneous_reservations_never_overshoot(pool):
    q = quota(pool, groq=Limit(rpd=100))
    await seed(pool, GROQ, 90, datetime.now(UTC) - timedelta(hours=2))
    results = await asyncio.gather(*(q.reserve(GROQ, 10) for _ in range(20)))
    assert sum(r.id is not None for r in results) == 5


async def test_groq_usage_expires_after_24_hours(pool):
    q = quota(pool, groq=Limit(rpd=100))
    await seed(pool, GROQ, 95, datetime.now(UTC) - timedelta(hours=24, minutes=1))
    assert (await q.reserve(GROQ, 10)).id


@pytest.mark.parametrize("hour, allowed", [(7, False), (9, True)])  # midnight Pacific is 08:00 UTC in January
async def test_gemini_day_resets_at_midnight_pacific(pool, hour, allowed):
    q = quota(pool, now=lambda: datetime(2027, 1, 3, hour, tzinfo=UTC), gemini=Limit(rpd=100, window="pacific_day"))
    await seed(pool, GEMINI, 95, datetime(2027, 1, 3, 6, tzinfo=UTC))
    assert bool((await q.reserve(GEMINI, 10)).id) is allowed


async def test_provider_header_can_lower_what_is_left_but_not_raise_it(pool):
    q = quota(pool, groq=Limit(rpd=100))
    q.sync(GROQ, remaining_requests=6)
    assert (await q.reserve(GROQ, 10)).id  # 94 used elsewhere, this is the 95th
    assert (await q.reserve(GROQ, 10)).reason == "daily_limit"

    await seed(pool, GROQ, 95, datetime.now(UTC) - timedelta(hours=2))
    q.sync(GROQ, remaining_requests=99)
    assert (await q.reserve(GROQ, 10)).reason == "daily_limit"


async def test_status_reports_use_against_limits_and_models_without_one(pool):
    q = quota(pool, groq=Limit(rpd=100, tpd=200_000))
    for model in (GROQ, GEMINI):
        r = await q.reserve(model, 500)
        await q.settle(r.id, Usage(1000, 400, 50), "ok")
    rows = {r["model"]: r for r in await q.status()}
    assert rows[GROQ]["requests"] == 1 and rows[GROQ]["request_limit"] == 100
    assert rows[GROQ]["tokens"] == 650 and rows[GROQ]["token_limit"] == 200_000
    assert rows[GEMINI]["requests"] == 1 and rows[GEMINI]["request_limit"] is None


async def test_an_old_provider_header_stops_blocking(pool):
    clock = [datetime.now(UTC)]
    q = quota(pool, now=lambda: clock[0], groq=Limit(rpd=100))
    q.sync(GROQ, remaining_requests=0)
    assert (await q.reserve(GROQ, 10)).reason == "daily_limit"
    clock[0] += timedelta(hours=1, minutes=1)
    assert (await q.reserve(GROQ, 10)).id
