"""Splits the knowledge base into chunks, keeps them in pgvector, and finds the few that match a question."""
import hashlib
import json
import re
from pathlib import Path
from typing import NamedTuple
from uuid import UUID

import asyncpg

from .kb import KB_PATH, Section, load_sections, words
from .llm.client import LLM

EMBEDDINGS = KB_PATH.with_name("embeddings.json")  # made by scripts/embed_kb.py, so a deploy needs no model call
DIMENSIONS = 768
LONG = 1200  # characters. Longer sections are split at their subheadings
SMALL = 80  # a part shorter than this joins the one before it
TOP = 4
CANDIDATES = 15  # from each kind of search
RRF = 60  # the usual constant for reciprocal rank fusion: how fast a lower rank loses value

# The file marks its numbered headings but not these, so they are listed. A table never contains one, so none is cut.
SUBHEADINGS = {
    "S1": ["Why we exist", "Our belief", "What we believe", "What we do", "Contact"],
    "S2": ["Background", "His role in every program", "Connect"],
    "S3.1": ["How the week works", "Curriculum, week by week", "What you will be able to do", "The two plans", "An honest note on jobs"],
    "S3.3": ["1. Practical projects and hands-on experience", "2. Placement support by Vijender for deserving candidates"],
    "S5.6": ["What the stories have in common"],
    "S6": ["Prizes", "How to participate", "Deliverables", "Mentoring during the hunt", "Why join", "Join the hunt"],
}


class Chunk(NamedTuple):
    id: str  # "S3.1#4": the fourth part of section S3.1. "S3.2" when the section is one chunk
    section_id: str
    path: str
    text: str


class Hit(NamedTuple):
    id: str
    vector_rank: int | None
    keyword_rank: int | None
    similarity: float | None = None  # cosine, 1 is the same meaning
    score: float | None = None  # both ranks merged. It decides the order


class Found(NamedTuple):
    chunks: list[Chunk]  # best first, each split section's opening included
    hits: list[Hit]  # what the search itself returned
    by: str


def make_chunks(sections: dict[str, Section]) -> list[Chunk]:
    chunks = []
    for s in sections.values():
        parent = sections.get(s.id.split(".")[0])
        path = f"{parent.title} > {s.title}" if parent and parent.id != s.id else s.title
        parts: list[tuple[str, list[str]]] = [("", [])]
        for line in s.text.split("\n"):
            if len(s.text) > LONG and line in SUBHEADINGS.get(s.id, ()):
                parts.append((line, []))
            parts[-1][1].append(line)
        kept: list[tuple[str, str]] = []
        for heading, lines in parts:
            text = "\n".join(lines)
            if kept and len(text) < SMALL:
                kept[-1] = (kept[-1][0], f"{kept[-1][1]}\n{text}")
            elif text:
                kept.append((heading, text))
        for n, (heading, text) in enumerate(kept, 1):
            chunks.append(Chunk(f"{s.id}#{n}" if len(kept) > 1 else s.id, s.id, f"{path} > {heading}" if heading else path, text))
    return chunks


def document(chunk: Chunk) -> str:
    """What is embedded for a chunk. This format and the one in Gemini.embed are the pair Google documents."""
    return f"title: {chunk.path} | text: {chunk.text}"


def digest(chunk: Chunk) -> str:
    return hashlib.sha256(document(chunk).encode()).hexdigest()[:16]


def load_embeddings(chunks: list[Chunk]) -> dict[str, list[float]]:
    saved = json.loads(EMBEDDINGS.read_text(encoding="utf-8"))["chunks"]
    if {c.id: digest(c) for c in chunks} != {id: c["digest"] for id, c in saved.items()}:
        raise RuntimeError("The knowledge base chunks changed. Run scripts/embed_kb.py.")
    return {id: c["embedding"] for id, c in saved.items()}


def _vector(values: list[float]) -> str:
    return json.dumps(values)


async def sync_chunks(pool: asyncpg.Pool) -> None:
    """Load the chunks into pgvector, unless this exact version is already there."""
    version = hashlib.sha256(EMBEDDINGS.read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:16]
    chunks = make_chunks(load_sections())
    vectors = load_embeddings(chunks)
    async with pool.acquire() as db, db.transaction():
        await db.execute("select pg_advisory_xact_lock(7202)")
        stored = await db.fetch("select version, count(*) as n from kb_chunks group by 1")
        if [(r["version"], r["n"]) for r in stored] == [(version, len(chunks))]:
            return
        await db.execute("delete from kb_chunks")
        await db.executemany(
            "insert into kb_chunks (id, section_id, path, content, embedding, version) values ($1, $2, $3, $4, $5::text::vector, $6)",
            [(c.id, c.section_id, c.path, c.text, _vector(vectors[c.id]), version) for c in chunks],
        )


COMPANY = re.compile(r"\balumnx( ai( labs)?)?\b", re.I)


def without_company(question: str) -> str:
    """Every chunk is about Alumnx, so its name only pulls the search towards the general sections."""
    rest = " ".join(COMPANY.sub(" ", question).split())
    return rest if words(rest) else question


SEARCH = """
with asked as (select replace(plainto_tsquery('english', $2)::text, '&', '|')::tsquery as words),
v as (
  select id, 1 - (embedding <=> $1::text::vector) as similarity, row_number() over (order by embedding <=> $1::text::vector, id) as rank from kb_chunks
  where $1::text is not null order by rank limit $3
),
k as (
  select id, row_number() over (order by ts_rank_cd(search, words, 1) desc, id) as rank from kb_chunks, asked
  where search @@ words order by rank limit $3
)
select id, v.rank as vector_rank, k.rank as keyword_rank, round(v.similarity::numeric, 3)::float as similarity,
  round(coalesce(1.0 / ($4 + v.rank), 0) + coalesce(1.0 / ($4 + k.rank), 0), 4)::float as score from v full join k using (id)
order by coalesce(1.0 / ($4 + v.rank), 0) + coalesce(1.0 / ($4 + k.rank), 0) desc, v.rank, id limit $5
"""


class Retriever:
    def __init__(self, pool: asyncpg.Pool, llm: LLM):
        self._pool, self._llm = pool, llm
        chunks = make_chunks(load_sections())
        self._chunks = {c.id: c for c in chunks}
        self._opening = {}
        for c in chunks:
            self._opening.setdefault(c.section_id, c)

    async def search(
        self, question: str, conversation_id: UUID | None = None, message_id: UUID | None = None, deadline: float = float("inf"),
        said: str = "",
    ) -> Found:
        """Vector and keyword search, merged by rank. If the question can't be embedded, keywords alone.

        said is the user's own wording. It joins the keyword search, because a rewritten question can lose an exact term.
        """
        question = without_company(question)
        vector = await self._llm.embed(question, conversation_id, message_id, deadline)
        rows = await self._pool.fetch(SEARCH, None if vector is None else _vector(vector), f"{question} {without_company(said)}", CANDIDATES, RRF, TOP)
        hits = [Hit(*r) for r in rows]
        found: dict[str, Chunk] = {}
        for hit in hits:
            chunk = self._chunks[hit.id]
            opening = self._opening[chunk.section_id]  # dates, prices and caveats that the part takes for granted
            found |= {c.id: c for c in (opening, chunk) if c.id not in found}
        return Found(list(found.values()), hits, "keywords only" if vector is None else "vectors and keywords")
