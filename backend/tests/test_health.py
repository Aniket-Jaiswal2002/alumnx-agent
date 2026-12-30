import asyncio

import pytest

from app import db

from conftest import TEST_DB, browser


async def test_health_reports_database(client):
    r = await client.get("/api/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "db": True}


@pytest.mark.parametrize("method", ["GET", "HEAD"])  # UptimeRobot's free monitors send HEAD
async def test_ping_answers_without_the_database_or_a_model(app, method):
    await app.state.pool.close()
    app.state.chat = None
    async with browser(app) as client:
        r = await client.request(method, "/health")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/json"
    assert r.text == ('{"status":"ok"}' if method == "GET" else "")


async def test_unknown_api_path_is_404_not_the_web_page(client):
    r = await client.get("/api/nope")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/json")


@pytest.mark.parametrize("query", ["?channel_binding=require", "?sslmode=disable&channel_binding=require"])
async def test_a_database_address_copied_from_neon_works(query):
    pool = await db.open_pool(TEST_DB + query)
    assert await pool.fetchval("select 1") == 1
    await pool.close()


async def test_idle_database_connections_close_and_reopen(monkeypatch):
    monkeypatch.setattr(db, "IDLE_SECONDS", 0.1, raising=False)
    pool = await db.open_pool(TEST_DB)
    await asyncio.sleep(0.5)
    assert pool.get_size() == 0
    assert await pool.fetchval("select 1") == 1
    await pool.close()
