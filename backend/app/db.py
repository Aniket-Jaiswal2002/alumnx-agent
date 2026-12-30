import json
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import asyncpg

SCHEMA = Path(__file__).with_name("schema.sql")
IDLE_SECONDS = 120  # Neon sleeps after 5 idle minutes and drops open connections, so close ours first


async def _setup(conn: asyncpg.Connection) -> None:
    await conn.set_type_codec("jsonb", encoder=json.dumps, decoder=json.loads, schema="pg_catalog")


def _without_channel_binding(dsn: str) -> str:
    """Neon's address includes channel_binding, which asyncpg would pass on as an unknown setting."""
    url = urlsplit(dsn)
    query = [(k, v) for k, v in parse_qsl(url.query) if k != "channel_binding"]
    return urlunsplit(url._replace(query=urlencode(query)))


async def open_pool(dsn: str) -> asyncpg.Pool:
    pool = await asyncpg.create_pool(
        _without_channel_binding(dsn),
        min_size=0,
        max_size=10,
        max_inactive_connection_lifetime=IDLE_SECONDS,
        init=_setup,
    )
    async with pool.acquire() as conn, conn.transaction():
        await conn.execute("select pg_advisory_xact_lock(7201)")  # one instance applies the schema at a time
        await conn.execute(SCHEMA.read_text(encoding="utf-8"))
    return pool
