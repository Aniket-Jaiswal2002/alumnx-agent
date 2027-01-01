"""Ask the dev set of 33 knowledge base questions through the real chat code, score them and save the run.

Run from the repo root:  .venv/Scripts/python evals/run_kb.py
With --held-out it asks the 15 held-out questions instead. It ran once per design, on 30 and 31 Dec 2026. One last
run is allowed, on the final code, and then no more: a set you can rerun is a set you can tune on.
With --full-kb it asks the dev set with the whole knowledge base in the prompt, the old design, to compare.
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
from app.evals import RESULTS, fingerprint, gate, load_questions, load_runs, score, search_hit, sync_runs  # noqa: E402
from app.kb import load_sections  # noqa: E402
from app.retrieval import Retriever, make_chunks, sync_chunks  # noqa: E402
from app.services import build_llm  # noqa: E402

AT_ONCE = 3
HELD_OUT = ROOT / "evals" / "kb_questions_held_out.json"
ROUNDS = 3  # a question the model was too busy to sort or answer is asked again
SECONDS_APART = 7  # three calls a question, and the Alumnx key allows 30 a minute. --fast skips this on a paid key


USAGE = """
select stage, count(*) as calls, avg(input_tokens)::float as input, avg(cached_tokens)::float as cached,
  avg(output_tokens)::float as output, avg(cost_usd)::float as cost
from llm_calls where stage in ('classify', 'embed', 'answer') and message_id is null and created_at >= $1 and status = 'ok' group by 1
"""


async def main(held_out: bool, full_kb: bool, fast: bool) -> None:
    kind = "kb_held_out" if held_out else "kb_full" if full_kb else "kb"
    if held_out and sum(r["kind"] == kind for r in load_runs()) >= 3:
        sys.exit("The held-out set has had its last run. Its scores stand.")
    settings, started, code = Settings(), datetime.now(UTC), fingerprint()  # now, so an edit during the run doesn't count as tested
    questions = load_questions(HELD_OUT) if held_out else load_questions()
    pool = await open_pool(settings.database_url)
    llm = build_llm(settings, pool, fallback=False)
    await sync_chunks(pool)
    sections = load_sections()
    chunks = {c.id: c for c in make_chunks(sections)}
    chat = Chat(llm, sections, None if full_kb else Retriever(pool, llm))
    slots, done, again, waiting = asyncio.Semaphore(AT_ONCE), {}, set(), {q["id"] for q in questions}

    async def ask(q: dict, turn: int) -> None:
        await asyncio.sleep(0 if fast else turn * SECONDS_APART)
        async with slots:
            reply = await chat.reply(q["question"], q["history"])
        outcome, problem = score(q, reply)
        busy = outcome == "no_reply" or reply.trace["sorted_by"] == "keywords"
        waiting.discard(q["id"])
        if busy:
            waiting.add(q["id"])
            again.add(q["id"])
        done[q["id"]] = {
            "id": q["id"], "type": q["type"], "question": q["question"], "outcome": outcome, "problem": problem,
            "answer": reply.content, "cited": [s.id for s in reply.sources], "expected_sections": q["sections"],
            "search": reply.trace.get("search"), "hit": search_hit(q, reply.trace, chunks),
            "check": reply.trace.get("check"), "ms": reply.trace["ms"], "sorted_by": reply.trace["sorted_by"],
        }
        print(f"{outcome:9} {reply.trace['ms'] / 1000:5.1f}s  {q['id']}  {problem}", flush=True)

    clock = time.monotonic()
    for _ in range(ROUNDS):
        await asyncio.gather(*(ask(q, turn) for turn, q in enumerate([q for q in questions if q["id"] in waiting])))
    cost = await pool.fetchval(
        "select coalesce(sum(cost_usd), 0)::float from llm_calls where stage in ('classify', 'embed', 'answer') and message_id is null and created_at >= $1", started
    )
    usage = {r["stage"]: dict(r) for r in await pool.fetch(USAGE, started)}
    per_query = {k: sum(u[k] for u in usage.values()) for k in ("input", "cached", "output", "cost")}
    results = [done[q["id"]] for q in questions]
    hits = [r["hit"] for r in results if r["hit"]]
    count = lambda outcome: sum(r["outcome"] == outcome for r in results)  # noqa: E731
    run = {
        "id": str(uuid4()), "kind": kind, "model": llm.providers[0].model_for("answer"), "key": llm.providers[0].name, "created_at": started.isoformat(),
        "fingerprint": code, "total": len(results), "passed": count("passed"), "unsupported": count("unsupported"),
        "no_reply": count("no_reply"), "median_ms": int(statistics.median(r["ms"] for r in results)), "cost_usd": cost,
        "asked_again": len(again),
        # One typical question: the average successful call of each stage, added up.
        "per_query": per_query, "stages": usage,
        "searched": len(hits), "section_hits": sum(h[0] for h in hits), "fact_hits": sum(h[1] for h in hits),
        "results": results,
    }
    RESULTS.mkdir(exist_ok=True)
    file = RESULTS / f"{kind}-{started:%Y-%m-%d-%H%M%S}.json"
    file.write_text(json.dumps(run, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    await sync_runs(pool)
    await pool.close()
    print(f"\n{run['passed']} of {run['total']} on {run['model']}, {run['unsupported']} unsupported, {run['no_reply']} no reply, "
          f"${cost:.4f}, {time.monotonic() - clock:.0f}s. Saved {file.name}")
    print(f"Per question: {per_query['input']:.0f} tokens in ({per_query['cached']:.0f} cached), {per_query['output']:.0f} out, ${per_query['cost']:.6f}")
    if hits:
        print(f"Search: right section came back {run['section_hits']} of {run['searched']}, every expected fact {run['fact_hits']} of {run['searched']}")
    print("Deploy gate:", gate(load_runs()) or "open")


if __name__ == "__main__":
    asyncio.run(main("--held-out" in sys.argv[1:], "--full-kb" in sys.argv[1:], "--fast" in sys.argv[1:]))
