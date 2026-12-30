import os

import httpx
import pytest

from app.config import Settings
from app.main import create_app

TEST_DB = os.environ.get("TEST_DATABASE_URL", "postgresql://postgres:test@127.0.0.1:5433/test")


@pytest.fixture
def settings():
    return Settings(_env_file=None, database_url=TEST_DB, cookie_secret="test-secret", cookie_secure=False)


@pytest.fixture
async def app(settings):
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        tables = await app.state.pool.fetch("select tablename from pg_tables where schemaname = 'public'")
        await app.state.pool.execute("truncate " + ", ".join(t["tablename"] for t in tables) + " cascade")
        yield app


def browser(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.fixture
async def client(app):
    async with browser(app) as c:
        yield c
