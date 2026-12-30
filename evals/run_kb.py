"""Ask the dev set of 30 knowledge base questions through the real chat code, score them and save the run.

Run from the repo root:  .venv/Scripts/python evals/run_kb.py
With --held-out it asks the 15 held-out questions instead. That works once: a set you can rerun is a set you can tune on.
Only the main model answers, with no fallback, so a score always belongs to one model.
"""
import asyncio
import json
import statistics
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.stdout.reconfigure(encoding="utf-8")

from app.chat import Chat  # noqa: E402
from app.config import Settings  # noqa: E402
from app.db import open_pool  # noqa: E402
from app.evals import RESULTS, fingerprint, gate, load_questions, load_runs, score, sync_runs  # noqa: E402
from app.kb import load_sections  # noqa: E402
from app.services import build_llm  # noqa: E402

AT_ONCE = 3
HELD_OUT = ROOT / "evals" / "kb_questions_held_out.json"
ROUNDS = 3  # a question the model was too busy for is asked again


async def main(held_out: bool) -> None:
    kind = "kb_held_out" if held_out else "kb"
    if held_out and any(r["kind"] == kind for r in load_runs()):
        sys.exit("The held-out set has already been run. Its score stands.")
    settings, started = Settings(), datetime.now(UTC)
    questions = load_questions(HELD_OUT) if held_out else load_questions()
    pool = await open_pool(settings.database_url)
    llm = build_llm(settings, pool, fallback=False)
    chat, slots, done, again = Chat(llm, load_sections()), asyncio.Semaphore(AT_ONCE), {}, set()

    async def ask(q: dict) -> None:
        async with slots:
            reply = await chat.reply(q["question"], q["history"])
        outcome, problem = score(q, reply)
        if outcome == "no_reply":
            again.add(q["id"])
        done[q["id"]] = {
            "id": q["id"], "type": q["type"], "question": q["question"], "outcome": outcome, "problem": problem,
            "answer": reply.content, "cited": [s.id for s in reply.sources], "expected_sections": q["sections"],
            "check": reply.trace.get("check"), "ms": reply.trace["ms"],
        }
        print(f"{outcome:9} {reply.trace['ms'] / 1000:5.1f}s  {q['id']}  {problem}", flush=True)

    clock = time.monotonic()
    for _ in range(ROUNDS):
        await asyncio.gather(*(ask(q) for q in questions if done.get(q["id"], {"outcome": "no_reply"})["outcome"] == "no_reply"))
    cost = await pool.fetchval(
        "select coalesce(sum(cost_usd), 0)::float from llm_calls where message_id is null and created_at >= $1", started
    )
    results = [done[q["id"]] for q in questions]
    count = lambda outcome: sum(r["outcome"] == outcome for r in results)  # noqa: E731
    run = {
        "id": str(uuid4()), "kind": kind, "model": llm.providers[0].model_for("answer"), "created_at": started.isoformat(),
        "fingerprint": fingerprint(), "total": len(results), "passed": count("passed"), "unsupported": count("unsupported"),
        "no_reply": count("no_reply"), "median_ms": int(statistics.median(r["ms"] for r in results)), "cost_usd": cost,
        "asked_again": len(again),
        "results": results,
    }
    RESULTS.mkdir(exist_ok=True)
    file = RESULTS / f"{kind}-{started:%Y-%m-%d-%H%M%S}.json"
    file.write_text(json.dumps(run, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    await sync_runs(pool)
    await pool.close()
    print(f"\n{run['passed']} of {run['total']} on {run['model']}, {run['unsupported']} unsupported, {run['no_reply']} no reply, "
          f"${cost:.4f}, {time.monotonic() - clock:.0f}s. Saved {file.name}")
    print("Deploy gate:", gate(load_runs()) or "open")


if __name__ == "__main__":
    asyncio.run(main("--held-out" in sys.argv[1:]))
