"""Counts every model attempt against each provider's daily and per-minute limits before it is sent."""
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Literal, NamedTuple
from uuid import UUID
from zoneinfo import ZoneInfo

import asyncpg
from pydantic import BaseModel

from .base import Usage
from .prices import PRICES, cost_usd

DAILY_SHARE = 0.95  # the rest absorbs differences between our count and the provider's
SYNC_LIFETIME = timedelta(hours=1)  # after this, try again rather than trust an old header
PACIFIC = ZoneInfo("America/Los_Angeles")


class Limit(BaseModel):
    """None means no limit is known: usage is still counted, but never blocked."""

    rpm: int | None = None
    rpd: int | None = None
    tpm: int | None = None
    tpd: int | None = None
    window: Literal["rolling_24h", "pacific_day"] = "rolling_24h"
    count_cached: bool = False


# Groq's free plan, from its rate limits page on 30 Dec 2026. Gemini's limits come from MODEL_LIMITS.
ALUMNX = "alumnx"  # the organiser's key: one limit over all its models
GROQ_FREE = Limit(rpm=10, rpd=100, tpm=8_000, tpd=200_000)
DEFAULT_LIMITS = {
    ALUMNX: Limit(rpm=28),  # it allows 30
    "openai/gpt-oss-120b": GROQ_FREE,
    "openai/gpt-oss-20b": GROQ_FREE,
    "gemini-helium": Limit(window="pacific_day", count_cached=True),
    "gemini-embedding-2": Limit(window="pacific_day", count_cached=True),
    "gemini-3.1-flash-lite": Limit(window="pacific_day", count_cached=True),
}


def limits_from(overrides: dict[str, dict]) -> dict[str, Limit]:
    return DEFAULT_LIMITS | {
        model: Limit(**(DEFAULT_LIMITS.get(model, Limit()).model_dump() | changes)) for model, changes in overrides.items()
    }


class Reservation(NamedTuple):
    id: UUID | None
    reason: str | None = None


class Quota:
    def __init__(self, pool: asyncpg.Pool, limits: dict[str, Limit], now: Callable[[], datetime] | None = None):
        self._pool, self._limits = pool, limits
        self._now = now or (lambda: datetime.now(UTC))
        self._synced: dict[str, tuple[datetime, int]] = {}

    def _limit(self, model: str, provider: str = "") -> Limit:
        return self._limits.get(ALUMNX if provider == ALUMNX else model) or Limit()

    def tokens_per_minute(self, model: str, provider: str = "") -> int | None:
        return self._limit(model, provider).tpm

    def _day_start(self, limit: Limit) -> datetime:
        now = self._now()
        if limit.window == "rolling_24h":
            return now - timedelta(hours=24)
        return now.astimezone(PACIFIC).replace(hour=0, minute=0, second=0, microsecond=0)

    async def _used(self, db, model: str, provider: str = "") -> asyncpg.Record:
        limit = self._limit(model, provider)
        synced_at = self._synced.get(model, (self._now(), 0))[0]
        return await db.fetchrow(
            """
            select count(*) as day_requests, coalesce(sum(tokens), 0)::bigint as day_tokens,
                   count(*) filter (where created_at > $3) as minute_requests,
                   coalesce(sum(tokens) filter (where created_at > $3), 0)::bigint as minute_tokens,
                   count(*) filter (where created_at > $5) as since_sync
            from (select created_at, input_tokens + output_tokens - case when $4 then 0 else cached_tokens end as tokens
                  from llm_calls where created_at > $2 and case when $6 then provider = $7 else model = $1 and provider <> $7 end) calls
            """,
            model, self._day_start(limit), self._now() - timedelta(minutes=1), limit.count_cached, synced_at,
            provider == ALUMNX, ALUMNX,
        )

    def _requests_today(self, model: str, used: asyncpg.Record) -> int:
        """Our own count, or the provider's if it has seen more use than we have."""
        limit = self._limit(model)
        synced_at = self._synced.get(model, (None, 0))[0]
        if limit.rpd is None or synced_at is None or self._now() - synced_at > SYNC_LIFETIME:
            return used["day_requests"]
        return max(used["day_requests"], limit.rpd - self._synced[model][1] + used["since_sync"])

    async def reserve(
        self, model: str, est_tokens: int, *, stage: str = "answer", provider: str = "",
        conversation_id: UUID | None = None, message_id: UUID | None = None,
    ) -> Reservation:
        limit = self._limit(model, provider)
        async with self._pool.acquire() as db, db.transaction():
            await db.execute("select pg_advisory_xact_lock(hashtext($1))", provider if provider == ALUMNX else model)
            used = await self._used(db, model, provider)
            if (limit.rpd is not None and self._requests_today(model, used) + 1 > limit.rpd * DAILY_SHARE) or (
                limit.tpd is not None and used["day_tokens"] + est_tokens > limit.tpd * DAILY_SHARE
            ):
                return Reservation(None, "daily_limit")
            if (limit.rpm is not None and used["minute_requests"] + 1 > limit.rpm) or (
                limit.tpm is not None and used["minute_tokens"] + est_tokens > limit.tpm
            ):
                return Reservation(None, "minute_limit")
            id = await db.fetchval(
                "insert into llm_calls (conversation_id, message_id, stage, provider, model, input_tokens, status, created_at) "
                "values ($1, $2, $3, $4, $5, $6, 'reserved', $7) returning id",
                conversation_id, message_id, stage, provider, model, est_tokens, self._now(),
            )
        return Reservation(id)

    async def settle(self, id: UUID, usage: Usage, status: str, latency_ms: int = 0, error: str | None = None) -> None:
        model = await self._pool.fetchval("select model from llm_calls where id = $1", id)
        await self._pool.execute(
            "update llm_calls set input_tokens = $2, cached_tokens = $3, output_tokens = $4, cost_usd = $5, "
            "status = $6, latency_ms = $7, error = $8 where id = $1",
            id, *usage, cost_usd(model, usage), status, latency_ms, error,
        )

    async def record_switch(
        self, stage: str, from_model: str, to_model: str | None, reason: str, message_id: UUID | None = None,
        from_provider: str | None = None, to_provider: str | None = None,
    ) -> None:
        """to_model is None when there was no other model to try."""
        await self._pool.execute(
            "insert into provider_events (stage, from_model, to_model, reason, message_id, from_provider, to_provider) "
            "values ($1, $2, $3, $4, $5, $6, $7)",
            stage, from_model, to_model, reason, message_id, from_provider, to_provider,
        )

    def sync(self, model: str, remaining_requests: int) -> None:
        self._synced[model] = (self._now(), remaining_requests)

    async def status(self) -> list[dict]:
        rows = []
        for model in PRICES:
            limit, used = self._limit(model), await self._used(self._pool, model)
            rows.append({
                "model": model, "requests": self._requests_today(model, used), "request_limit": limit.rpd,
                "tokens": used["day_tokens"], "token_limit": limit.tpd,
            })
        return rows
