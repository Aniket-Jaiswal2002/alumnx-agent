"""Embed every knowledge base chunk and save the vectors in kb/embeddings.json. Run it after the knowledge base or the chunking changes.

Run from the project folder: .venv/Scripts/python scripts/embed_kb.py
Costs about $0.002.
"""
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
sys.stdout.reconfigure(encoding="utf-8")

from app.config import Settings  # noqa: E402
from app.kb import load_sections  # noqa: E402
from app.llm.base import Overloaded, RateLimited  # noqa: E402
from app.llm.gemini import GeminiEmbedder  # noqa: E402
from app.retrieval import DIMENSIONS, EMBEDDINGS, digest, document, make_chunks  # noqa: E402


async def main() -> None:
    embedder, slots, chunks = GeminiEmbedder(Settings().gemini_api_key, DIMENSIONS), asyncio.Semaphore(4), make_chunks(load_sections())

    async def one(chunk):
        async with slots:
            for wait in (2, 10, 30, None):
                try:
                    return await embedder.embed_text(document(chunk))
                except (RateLimited, Overloaded):
                    if wait is None:
                        raise
                    await asyncio.sleep(wait)

    done = await asyncio.gather(*(one(c) for c in chunks))
    lines = [
        f'  {json.dumps(c.id)}: {json.dumps({"digest": digest(c), "embedding": [round(v, 6) for v in vector]})}'
        for c, (vector, _) in zip(chunks, done, strict=True)
    ]
    head = f'{{"model": "{embedder.model}", "dimensions": {DIMENSIONS}, "chunks": {{\n'
    EMBEDDINGS.write_text(head + ",\n".join(lines) + "\n}}\n", encoding="utf-8", newline="\n")
    for c, (_, usage) in zip(chunks, done, strict=True):
        print(f"{usage.input_tokens:5} tokens  {c.id:7} {c.path}")
    print(f"{len(chunks)} chunks, {sum(u.input_tokens for _, u in done)} tokens")


asyncio.run(main())
