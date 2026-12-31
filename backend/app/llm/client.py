import asyncio
import logging
import math
import time
from collections.abc import Sequence
from typing import TypeVar
from uuid import UUID

from pydantic import BaseModel

from ..privacy import may_share
from .base import MAX_OUTPUT_TOKENS, BadOutput, BudgetUsed, LLMUnavailable, Overloaded, Provider, ProviderError, RateLimited, Usage
from .budget import Budget
from .prices import cost_usd
from .quota import ALUMNX, Quota

T = TypeVar("T", bound=BaseModel)
log = logging.getLogger(__name__)

CHARS_PER_TOKEN = 4.4  # measured on the knowledge base
ATTEMPTS = 2
CALL_SECONDS = 20  # for one whole attempt
SWITCH_SECONDS = 12  # the same, when another model is waiting to take over
PAUSE_SECONDS = 60  # how long to skip a model that timed out
LONG_WAIT_SECONDS = 90  # a provider asking for more than this has run out for the day
EMBED_SECONDS = 5  # for the search. After this, keywords alone do it
ROUND_SECONDS = 3  # wait before asking every model again
PASSING = {"rate_limited", "minute_limit", "overloaded", "timeout"}  # reasons that may be gone in a few seconds


def estimate_tokens(messages: list[dict]) -> int:
    return int(sum(len(m["content"]) for m in messages) / CHARS_PER_TOKEN) + MAX_OUTPUT_TOKENS // 2


class LLM:
    def __init__(
        self, providers: Sequence[Provider], quota: Quota, retry_delay: float = 1.0,
        call_seconds: float = CALL_SECONDS, pause_seconds: float = PAUSE_SECONDS,
        switch_seconds: float = SWITCH_SECONDS, round_delay: float = ROUND_SECONDS,
        embedders: Sequence = (), budget: Budget | None = None,
    ):
        self.providers, self.quota, self._retry_delay = list(providers), quota, retry_delay
        self._call_seconds, self._pause_seconds = call_seconds, pause_seconds
        self._switch_seconds, self._round_delay = min(switch_seconds, call_seconds), round_delay
        self.embedders, self.budget = list(embedders), budget
        # By provider and model: two keys can serve the same model.
        self._paused_until: dict[tuple[str, str], float] = {}
        self._blocked_until: dict[tuple[str, str], float] = {}  # the provider itself said to wait this long

    async def complete(
        self, stage: str, messages: list[dict], schema: type[T],
        conversation_id: UUID | None = None, message_id: UUID | None = None, deadline: float = math.inf,
        keep_trying: bool = False, private: bool = False,
    ) -> T:
        """deadline is a time.monotonic() value. No attempt starts or runs past it.

        keep_trying asks every model again until the deadline, as long as one of them was only busy.
        private marks text about a person, such as anything from a resume. It never goes to the organiser's key.
        """
        providers, first_round = self._allowed(self.providers, stage, messages, private), True
        while True:
            reasons = set()
            for i, provider in enumerate(providers):
                model = provider.model_for(stage)
                backup = providers[i + 1] if i + 1 < len(providers) else None
                seconds = self._switch_seconds if backup else self._call_seconds
                value, reason = await self._try(
                    provider, model, stage, messages, schema, conversation_id, message_id, deadline, seconds,
                    skip_paused=first_round,  # later, a model that hung before is better than nothing
                )
                if value is not None:
                    return value
                reasons.add(reason)
                if first_round:
                    await self.quota.record_switch(
                        stage, model, backup.model_for(stage) if backup else None, reason, message_id,
                        provider.name, backup.name if backup else None,
                    )
            if not (keep_trying and reasons & PASSING and time.monotonic() + self._round_delay < deadline):
                raise LLMUnavailable()
            first_round = False
            await asyncio.sleep(self._round_delay)

    def _allowed(self, choices: list, stage: str, messages: list[dict], private: bool) -> list:
        """The organiser's key is left out unless this text may be shared. This is the only way to reach any key."""
        share = not private and may_share(stage, messages)
        return [c for c in choices if share or c.name != ALUMNX]

    async def embed(
        self, text: str, conversation_id: UUID | None = None, message_id: UUID | None = None, deadline: float = math.inf,
        private: bool = False,
    ) -> list[float] | None:
        """The question as a vector, or None if that failed. The search then goes by keywords alone."""
        embedders = self._allowed(self.embedders, "embed", [{"role": "user", "content": text}], private)
        ends = min(deadline, time.monotonic() + EMBED_SECONDS)
        for i, embedder in enumerate(embedders):
            backup = embedders[i + 1] if i + 1 < len(embedders) else None
            limit = EMBED_SECONDS / 2 if backup else EMBED_SECONDS
            vector, reason = await self._embed_with(embedder, text, conversation_id, message_id, ends, limit)
            if vector is not None:
                return vector
            await self.quota.record_switch(
                "embed", embedder.model, backup.model if backup else "keyword search", reason, message_id,
                embedder.name, backup.name if backup else None,
            )
        return None

    async def _embed_with(self, embedder, text, conversation_id, message_id, ends, limit):
        reason, estimate = "error", len(text) // 4 + 10
        for attempt in range(ATTEMPTS):
            if attempt:
                await asyncio.sleep(self._retry_delay / 2)
            if not await self._affordable(embedder, embedder.model, estimate):
                return None, "budget"
            slot = await self.quota.reserve(
                embedder.model, estimate, stage="embed", provider=embedder.name,
                conversation_id=conversation_id, message_id=message_id,
            )
            if slot.id is None:
                return None, slot.reason
            started, usage, status, retry = time.monotonic(), Usage(), "failed", True
            try:
                async with asyncio.timeout(max(0, min(limit, ends - started))):
                    vector, usage = await embedder.embed(text)
                status = "ok"
                return vector, None
            except TimeoutError:
                reason, retry = "timeout", False
            except BudgetUsed:
                reason, retry = "budget", False
            except RateLimited:
                reason = "rate_limited"
            except Overloaded:
                reason = "overloaded"
            except Exception as e:  # the search still works without the vector
                reason = "error"
                log.warning("%s failed: %s", embedder.model, type(e).__name__)
            finally:
                await self.quota.settle(slot.id, usage, status, int((time.monotonic() - started) * 1000),
                                        None if status == "ok" else reason)
            if not retry:
                break
        return None, reason

    async def _affordable(self, provider, model: str, tokens: int) -> bool:
        if provider.name != ALUMNX or self.budget is None:
            return True
        return await self.budget.allows(float(cost_usd(model, Usage(tokens))))

    def _fit(self, provider: str, model: str, messages: list[dict]) -> list[dict]:
        """Drop the oldest history if the request could never fit the model's per-minute token limit."""
        tpm = self.quota.tokens_per_minute(model, provider)
        while tpm is not None and len(messages) > 2 and estimate_tokens(messages) > tpm:
            messages = [messages[0], *messages[2:]]
        return messages

    async def _try(self, provider, model, stage, messages, schema, conversation_id, message_id, deadline, limit, skip_paused):
        """Return (value, None), or (None, reason) once this model should be given up on."""
        key = (provider.name, model)
        if time.monotonic() < self._blocked_until.get(key, 0):
            return None, "daily_limit"
        if skip_paused and time.monotonic() < self._paused_until.get(key, 0):
            return None, "timeout"
        messages = self._fit(provider.name, model, messages)
        estimate, reason = estimate_tokens(messages), "error"
        for attempt in range(ATTEMPTS):
            if attempt:
                await asyncio.sleep(self._retry_delay)
            if not await self._affordable(provider, model, estimate):
                return None, "budget"
            seconds = min(limit, deadline - time.monotonic())  # after the budget check, which may have to wait
            if seconds <= 0:
                return None, "timeout"
            slot = await self.quota.reserve(
                model, estimate, stage=stage, provider=provider.name,
                conversation_id=conversation_id, message_id=message_id,
            )
            if slot.id is None:
                return None, slot.reason
            started, usage, status, retry = time.monotonic(), Usage(), "failed", True
            try:
                async with asyncio.timeout(seconds):
                    done = await provider.complete(model, messages, schema)
                usage, status = done.usage, "ok"
                if done.remaining_requests is not None:
                    self.quota.sync(model, done.remaining_requests)
                return done.value, None
            except TimeoutError:
                # The provider may still count and bill the call, so keep the estimate.
                reason, retry, usage = "timeout", False, Usage(input_tokens=estimate)
                if seconds == limit:
                    self._paused_until[key] = time.monotonic() + self._pause_seconds
                log.warning("%s timed out on %s", model, stage)
            except RateLimited as e:
                reason = "rate_limited"
                if e.retry_after and e.retry_after > LONG_WAIT_SECONDS:
                    self._blocked_until[key] = time.monotonic() + e.retry_after
                    reason, retry = "daily_limit", False
            except BudgetUsed:
                reason, retry = "budget", False
            except BadOutput as e:
                reason, usage = "bad_output", e.usage
            except Overloaded:
                reason, retry = "overloaded", False
            except ProviderError as e:
                reason, retry = "error", e.retry
                log.warning("%s failed on %s: %s", model, stage, e)
            except Exception as e:  # an SDK bug must not take the chat down
                reason, retry = "error", False
                log.error("%s raised %s on %s", model, type(e).__name__, stage)
            finally:
                await self.quota.settle(slot.id, usage, status, int((time.monotonic() - started) * 1000),
                                        None if status == "ok" else reason)
            if not retry:
                break
        return None, reason
