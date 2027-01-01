"""Embed every knowledge base chunk and save the vectors in kb/embeddings.json. Run it after the knowledge base or the chunking changes.

Run from the project folder: .venv/Scripts/python scripts/embed_kb.py
Uses the organiser's key and costs about $0.002. The key allows 30 requests a minute, so it takes a minute or two.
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
from app.services import ALUMNX_URL  # noqa: E402


async def main(key: str, url: str = ALUMNX_URL, out: Path = EMBEDDINGS) -> None:
    embedder, slots, chunks = GeminiEmbedder(key, DIMENSIONS, url), asyncio.Semaphore(4), make_chunks(load_sections())

    async def one(chunk):
        async with slots:
            for wait in (5, 20, 60, None):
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
    out.write_text(head + ",\n".join(lines) + "\n}}\n", encoding="utf-8", newline="\n")
    for c, (_, usage) in zip(chunks, done, strict=True):
        print(f"{usage.input_tokens:5} tokens  {c.id:7} {c.path}")
    print(f"{len(chunks)} chunks, {sum(u.input_tokens for _, u in done)} tokens")


if __name__ == "__main__":
    asyncio.run(main(Settings().gemini_fde_talent_hunt_key))
