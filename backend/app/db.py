import json
from pathlib import Path

import asyncpg

SCHEMA = Path(__file__).with_name("schema.sql")


async def _setup(conn: asyncpg.Connection) -> None:
    await conn.set_type_codec("jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")


async def open_pool(dsn: str) -> asyncpg.Pool:
    pool = await asyncpg.create_pool(dsn, min_size=1, max_size=10, init=_setup)
    async with pool.acquire() as conn, conn.transaction():
        await conn.execute("select pg_advisory_xact_lock(7201)")  # one instance applies the schema at a time
        await conn.execute(SCHEMA.read_text(encoding="utf-8"))
    return pool
