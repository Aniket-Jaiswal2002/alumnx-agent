"""The helper scripts outside the app. They broke unnoticed once, when a key was retired."""
import importlib.util
import json
from pathlib import Path

import pytest

from app.retrieval import DIMENSIONS, digest, make_chunks
from app.kb import load_sections
from test_alumnx_key import Google

ROOT = Path(__file__).resolve().parents[2]


def load(path):
    spec = importlib.util.spec_from_file_location(Path(path).stem, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def test_embed_kb_uses_the_organisers_key_and_writes_every_chunk(tmp_path):
    google, out = Google(), tmp_path / "embeddings.json"
    await load("scripts/embed_kb.py").main("test-key", google.url, out)
    made, chunks = json.loads(out.read_text(encoding="utf-8")), make_chunks(load_sections())
    assert made["model"] == "gemini-embedding-2" and made["dimensions"] == DIMENSIONS
    assert {i: c["digest"] for i, c in made["chunks"].items()} == {c.id: digest(c) for c in chunks}
    assert len(google.seen) == len(chunks)


async def test_the_held_out_set_has_one_last_run(monkeypatch):
    run_kb = load("evals/run_kb.py")

    def stop():
        raise RuntimeError("it would run now")

    monkeypatch.setattr(run_kb, "Settings", stop)
    monkeypatch.setattr(run_kb, "load_runs", lambda: [{"kind": "kb_held_out"}] * 2)
    with pytest.raises(RuntimeError, match="it would run now"):
        await run_kb.main(True, False, False)
    monkeypatch.setattr(run_kb, "load_runs", lambda: [{"kind": "kb_held_out"}] * 3)
    with pytest.raises(SystemExit, match="Its scores stand"):
        await run_kb.main(True, False, False)
