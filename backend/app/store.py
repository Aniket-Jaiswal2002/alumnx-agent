"""Saved conversations. Every read and write is limited to the browser that owns the conversation."""
from uuid import UUID

import asyncpg

from .chat import Reply

TITLE_CHARS = 40

MESSAGES = """
select m.id, m.role, m.content, m.kind, m.category, m.meta, m.created_at, f.value as feedback,
       coalesce(u.tokens, 0)::int as tokens, coalesce(u.cost, 0)::float as cost_usd
from messages m
left join feedback f on f.message_id = m.id
left join lateral (
  select sum(input_tokens + output_tokens) as tokens, sum(cost_usd) as cost
  from llm_calls where message_id = (m.meta ->> 'question_id')::uuid
) u on true
"""


def _message(row: asyncpg.Record) -> dict:
    message = {
        "id": str(row["id"]), "role": row["role"], "content": row["content"], "created_at": row["created_at"].isoformat(),
    }
    if row["role"] == "assistant":
        message |= {
            "kind": row["kind"], "category": row["category"], "feedback": row["feedback"],
            "sources": row["meta"].get("sources", []), "jobs": row["meta"].get("jobs", []),
            "usage": {"tokens": row["tokens"], "cost_usd": row["cost_usd"]},
        }
    return message


def _titles(jobs: list[dict] | None) -> str:
    """The cards are not part of the text, so the model needs to be told which jobs were shown."""
    return "".join(f"\n- {j['title']}" + (f" at {j['company']}" if j["company"] else "") for j in jobs or [])


class Store:
    def __init__(self, pool: asyncpg.Pool):
        self._pool = pool

    async def create(self, browser_id: UUID) -> UUID:
        return await self._pool.fetchval("insert into conversations (browser_id) values ($1) returning id", browser_id)

    async def conversations(self, browser_id: UUID) -> list[dict]:
        rows = await self._pool.fetch(
            "select id, title, updated_at from conversations c where browser_id = $1 "
            "and exists (select 1 from messages where conversation_id = c.id) order by updated_at desc limit 100",
            browser_id,
        )
        return [{"id": str(r["id"]), "title": r["title"], "updated_at": r["updated_at"].isoformat()} for r in rows]

    async def owns(self, browser_id: UUID, conversation_id: UUID) -> bool:
        return await self._pool.fetchval(
            "select exists (select 1 from conversations where id = $1 and browser_id = $2)", conversation_id, browser_id
        )

    async def get(self, conversation_id: UUID) -> dict:
        title = await self._pool.fetchval("select title from conversations where id = $1", conversation_id)
        rows = await self._pool.fetch(MESSAGES + "where m.conversation_id = $1 order by m.created_at", conversation_id)
        messages = [_message(r) for r in rows]
        used = [m["usage"] for m in messages if "usage" in m]
        return {
            "id": str(conversation_id), "title": title, "messages": messages,
            "usage": {"tokens": sum(u["tokens"] for u in used), "cost_usd": sum(u["cost_usd"] for u in used)},
        }

    async def recent(self, conversation_id: UUID, limit: int, before: UUID) -> list[dict]:
        rows = await self._pool.fetch(
            "select role, content, kind, meta -> 'jobs' as jobs from messages where conversation_id = $1 and kind is distinct from 'error' "
            "and created_at < (select created_at from messages where id = $3) "
            "order by created_at desc limit $2", conversation_id, limit, before,
        )
        return [{"role": r["role"], "content": r["content"] + _titles(r["jobs"]), "kind": r["kind"]} for r in reversed(rows)]

    async def save_profile(self, conversation_id: UUID, profile: dict) -> None:
        async with self._pool.acquire() as db, db.transaction():
            await db.execute("delete from resume_profiles where conversation_id = $1", conversation_id)
            await db.execute("insert into resume_profiles (conversation_id, profile) values ($1, $2)", conversation_id, profile)

    async def profile(self, conversation_id: UUID) -> dict | None:
        return await self._pool.fetchval("select profile from resume_profiles where conversation_id = $1", conversation_id)

    async def last_ask(self, conversation_id: UUID) -> dict | None:
        """What the last job search in this chat looked for, so "only in Pune" can narrow it."""
        return await self._pool.fetchval(
            "select meta -> 'trace' -> 'jobs' -> 'ask' from messages where conversation_id = $1 and role = 'assistant' and kind = 'jobs' "
            "order by created_at desc limit 1", conversation_id,
        )

    async def sent_since(self, browser_id: UUID, minutes: int) -> int:
        return await self._pool.fetchval(
            "select count(*) from messages m join conversations c on c.id = m.conversation_id "
            "where c.browser_id = $1 and m.role = 'user' and m.created_at > now() - make_interval(mins => $2)",
            browser_id, minutes,
        )

    async def asked_in(self, question_id: UUID) -> UUID | None:
        return await self._pool.fetchval(
            "select conversation_id from messages where id = $1 and role = 'user'", question_id
        )

    async def reply_to(self, question_id: UUID) -> dict | None:
        row = await self._pool.fetchrow(
            MESSAGES + "where m.conversation_id = (select conversation_id from messages where id = $1) "
            "and m.meta ->> 'question_id' = $1::text", question_id,
        )
        return _message(row) if row else None

    async def rate(self, browser_id: UUID, message_id: UUID, value: str | None) -> bool:
        """Save, change or (with None) take back what a person thought of a reply. False if it isn't their reply."""
        async with self._pool.acquire() as db, db.transaction():
            conversation = await db.fetchval(
                "select c.id from messages m join conversations c on c.id = m.conversation_id "
                "where m.id = $1 and m.role = 'assistant' and c.browser_id = $2", message_id, browser_id,
            )
            if conversation is None:
                return False
            if value is None:
                await db.execute("delete from feedback where message_id = $1", message_id)
            else:
                await db.execute(
                    "insert into feedback (message_id, conversation_id, value) values ($1, $2, $3) "
                    "on conflict (message_id) do update set value = excluded.value, created_at = now()",
                    message_id, conversation, value,
                )
        return True

    async def add_question(self, conversation_id: UUID, id: UUID, text: str) -> None:
        title = " ".join(text.split())
        if len(title) > TITLE_CHARS:
            title = title[: TITLE_CHARS - 1].rstrip() + "…"
        async with self._pool.acquire() as db, db.transaction():
            await db.execute(
                "update conversations set updated_at = now(), title = case when exists "
                "(select 1 from messages where conversation_id = $1) then title else $2 end where id = $1",
                conversation_id, title,
            )
            await db.execute(
                "insert into messages (id, conversation_id, role, content) values ($1, $2, 'user', $3)",
                id, conversation_id, text,
            )

    async def add_reply(self, conversation_id: UUID, question_id: UUID, reply: Reply) -> dict:
        meta = {"question_id": str(question_id)} | reply.model_dump(include={"sources", "jobs", "trace"})
        id = await self._pool.fetchval(
            "insert into messages (conversation_id, role, content, kind, category, meta) "
            "values ($1, 'assistant', $2, $3, $4, $5) returning id",
            conversation_id, reply.content, reply.kind, reply.category, meta,
        )
        return _message(await self._pool.fetchrow(MESSAGES + "where m.id = $1", id))
