import asyncio
import logging
import time
from collections.abc import Sequence
from typing import TypeVar
from uuid import UUID

from pydantic import BaseModel

from .base import MAX_OUTPUT_TOKENS, BadOutput, LLMUnavailable, Provider, ProviderError, RateLimited, Usage
from .quota import Quota

T = TypeVar("T", bound=BaseModel)
log = logging.getLogger(__name__)

CHARS_PER_TOKEN = 4.4  # measured on the knowledge base
ATTEMPTS = 2


def estimate_tokens(messages: list[dict]) -> int:
    return int(sum(len(m["content"]) for m in messages) / CHARS_PER_TOKEN) + MAX_OUTPUT_TOKENS // 2


class LLM:
    def __init__(self, providers: Sequence[Provider], quota: Quota, retry_delay: float = 1.0):
        self._providers, self.quota, self._retry_delay = list(providers), quota, retry_delay

    async def complete(
        self, stage: str, messages: list[dict], schema: type[T],
        conversation_id: UUID | None = None, message_id: UUID | None = None,
    ) -> T:
        for i, provider in enumerate(self._providers):
            model = provider.model_for(stage)
            value, reason = await self._try(provider, model, stage, messages, schema, conversation_id, message_id)
            if value is not None:
                return value
            backup = self._providers[i + 1].model_for(stage) if i + 1 < len(self._providers) else None
            await self.quota.record_switch(stage, model, backup, reason)
        raise LLMUnavailable()

    async def _try(self, provider, model, stage, messages, schema, conversation_id, message_id):
        """Return (value, None), or (None, reason) once this provider should be given up on."""
        reason = "error"
        for attempt in range(ATTEMPTS):
            if attempt:
                await asyncio.sleep(self._retry_delay)
            slot = await self.quota.reserve(
                model, estimate_tokens(messages), stage=stage, provider=provider.name,
                conversation_id=conversation_id, message_id=message_id,
            )
            if slot.id is None:
                return None, slot.reason
            started, usage, status, retry = time.monotonic(), Usage(), "failed", True
            try:
                done = await provider.complete(model, messages, schema)
                usage, status = done.usage, "ok"
                if done.remaining_requests is not None:
                    self.quota.sync(model, done.remaining_requests)
                return done.value, None
            except RateLimited:
                reason = "rate_limited"
            except BadOutput as e:
                reason, usage = "error", e.usage
            except ProviderError as e:
                reason, retry = "error", e.retry
                log.warning("%s failed on %s: %s", model, stage, e)
            except Exception as e:  # an SDK bug must not take the chat down
                reason, retry = "error", False
                log.error("%s raised %s on %s", model, type(e).__name__, stage)
            finally:
                await self.quota.settle(slot.id, usage, status, int((time.monotonic() - started) * 1000))
            if not retry:
                break
        return None, reason
