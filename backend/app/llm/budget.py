"""Keeps the organiser's Gemini key below its monthly budget, so it never fails in the middle of a chat."""
import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import asyncpg
import httpx

STOP_SHARE = 0.90
DEFAULT_BUDGET_USD = 0.55  # Rs 50, from the organiser's instructions
REFRESH = timedelta(minutes=5)
RETRY = timedelta(minutes=1)  # after the usage page did not answer
TIMEOUT_SECONDS = 4
log = logging.getLogger(__name__)


class Budget:
    """Asks the usage page now and then, and adds what our own log shows since. Checked only when the key is needed,
    so there is no timer to keep the database awake."""

    def __init__(self, pool: asyncpg.Pool, base_url: str, key: str, now: Callable[[], datetime] | None = None):
        self._pool, self._url, self._key = pool, f"{base_url}/v1/usage", key
        self._now = now or (lambda: datetime.now(UTC))
        self._budget, self._spent, self._at = DEFAULT_BUDGET_USD, 0.0, None
        self._next = datetime.min.replace(tzinfo=UTC)
        self._lock = asyncio.Lock()

    async def _refresh(self) -> None:
        async with self._lock:
            now = self._now()
            if now < self._next:
                return
            self._next = now + RETRY
            try:
                async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as http:
                    reply = await http.get(self._url, headers={"Authorization": f"Bearer {self._key}"})
                reply.raise_for_status()
                usage = reply.json()
                self._budget, self._spent = float(usage["budget_usd"]), float(usage["spent_usd"])
                self._at, self._next = now, now + REFRESH
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
                log.warning("Could not read the Alumnx budget: %s", type(e).__name__)  # the error may hold the key

    async def _total(self) -> float:
        now = self._now()
        month = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        known = self._at is not None and self._at >= month
        ours = await self._pool.fetchval(
            "select coalesce(sum(cost_usd), 0)::float from llm_calls where provider = 'alumnx' and created_at >= $1",
            self._at if known else month,
        )
        return ours + (self._spent if known else 0)

    async def allows(self, cost_usd: float) -> bool:
        await self._refresh()
        return await self._total() + cost_usd <= self._budget * STOP_SHARE

    async def status(self) -> dict:
        await self._refresh()
        spent = await self._total()
        return {
            "budget_usd": self._budget, "spent_usd": spent, "left_usd": max(0.0, self._budget - spent),
            "stop_at_usd": self._budget * STOP_SHARE, "stopped": spent >= self._budget * STOP_SHARE,
            "source": "the Alumnx usage page" if self._at else "our own log",
            "checked_at": self._at.isoformat() if self._at else None,
        }
