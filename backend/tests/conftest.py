import os

import httpx
import pytest

from app.config import Settings
from app.llm.base import Completion, Usage
from app.main import create_app

TEST_DB = os.environ.get("TEST_DATABASE_URL", "postgresql://postgres:test@127.0.0.1:5433/test")


@pytest.fixture
def settings():
    return Settings(_env_file=None, database_url=TEST_DB, cookie_secret="test-secret", cookie_secure=False)


@pytest.fixture
async def app(settings):
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        tables = await app.state.pool.fetch("select tablename from pg_tables where schemaname = 'public' and tablename <> 'kb_chunks'")
        await app.state.pool.execute("truncate " + ", ".join(t["tablename"] for t in tables) + " cascade")
        yield app


def browser(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.fixture
async def client(app):
    async with browser(app) as c:
        yield c


class FakeProvider:
    """Returns queued results in order. An exception in the queue is raised instead."""

    def __init__(self, *responses, name="gemini", model="gemini-helium"):
        self.name, self.model, self.queue, self.calls = name, model, list(responses), []

    def model_for(self, stage):
        return self.model

    async def complete(self, model, messages, schema):
        self.calls.append({"model": model, "messages": messages, "schema": schema})
        item = self.queue.pop(0)
        if isinstance(item, Exception):
            raise item
        value, usage = item if isinstance(item, tuple) else (item, Usage(100, 0, 10))
        return Completion(value, usage)


def fake_groq(*responses):
    return FakeProvider(*responses, name="groq", model="openai/gpt-oss-120b")


@pytest.fixture
async def pool(app):
    return app.state.pool
