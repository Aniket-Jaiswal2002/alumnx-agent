"""Times the parts of a reply that are not model calls, so a trace accounts for the whole wait."""
import time
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime


class Recorder:
    def __init__(self):
        self.started_at, self._started, self.stages = datetime.now(UTC), time.monotonic(), []

    def now_ms(self) -> int:
        return int((time.monotonic() - self._started) * 1000)

    def trace(self) -> dict:
        return {"started_at": self.started_at.isoformat(), "stages": self.stages}


_current: ContextVar[Recorder | None] = ContextVar("recorder", default=None)


@contextmanager
def recording():
    recorder = Recorder()
    token = _current.set(recorder)
    try:
        yield recorder
    finally:
        _current.reset(token)


class Timed:
    """Stands in for anything with a search method, and notes how long each search took. Nothing else changes."""

    def __init__(self, inner, stage: str):
        self._inner, self._stage = inner, stage

    async def search(self, *args, **kwargs):
        recorder = _current.get()
        if recorder is None:
            return await self._inner.search(*args, **kwargs)
        start, ok = recorder.now_ms(), False
        try:
            found = await self._inner.search(*args, **kwargs)
            ok = True
            return found
        finally:
            recorder.stages.append({"stage": self._stage, "start_ms": start, "ms": recorder.now_ms() - start, "ok": ok})
