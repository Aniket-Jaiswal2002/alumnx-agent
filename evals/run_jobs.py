"""Match made-up resumes, and what is typed after them, to saved job lists through the real code, score the results and save the run.

Run from the repo root:  .venv/Scripts/python evals/run_jobs.py
The job lists are saved, so a score changes only when our code or the model does. It uses the Alumnx key: don't run it at the same time as run_kb.py, because the two would share its 30 calls a minute.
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

from app.chat import REPLY_SECONDS  # noqa: E402
from app.config import Settings  # noqa: E402
from app.db import open_pool  # noqa: E402
from app.evals import JOB_CASES, RESULTS, fingerprint, job_files, jobs_gate, load_runs, padding, score_jobs, score_step, sync_runs  # noqa: E402
from app.jobs.portal import Job  # noqa: E402
from app.jobs.rank import Jobs  # noqa: E402
from app.services import build_llm  # noqa: E402


class SavedBoard:
    def __init__(self, jobs: list[dict]):
        self._jobs = [Job(**j | {"skills": tuple(j["skills"])}) for j in jobs]

    async def search(self, resume: str, keywords: list[str], wide: bool = False) -> list[Job]:
        return self._jobs


class OneProfile:
    """What the database would remember about one chat."""

    saved: dict | None = None
    ask: dict | None = None

    async def save_profile(self, conversation_id, profile: dict) -> None:
        self.saved = profile

    async def profile(self, conversation_id) -> dict | None:
        return self.saved

    async def last_ask(self, conversation_id) -> dict | None:
        return self.ask


async def main() -> None:
    started, clock, code = datetime.now(UTC), time.monotonic(), fingerprint(job_files())
    settings, cases = Settings(), json.loads(JOB_CASES.read_text(encoding="utf-8"))
    pool = await open_pool(settings.database_url)
    llm = build_llm(settings, pool, fallback=False)

    async def match(case: dict) -> dict:
        store = OneProfile()
        jobs, outcome, problem, lines, took, cards = Jobs(llm, SavedBoard(case["jobs"]), store), "passed", "", [], 0, []
        steps = [*([None] if case["resume"] else []), *case.get("then", [])]
        for step in steps:
            clock = time.monotonic()
            if step:
                call = {"message_id": None, "deadline": clock + REPLY_SECONDS}
                reply = await jobs.search(step["text"], step["query"], step["use_resume"], **call)
                result = score_step(case, step, reply.jobs)
            else:
                reply = await jobs.upload(case["resume"], None, None)
                result = score_jobs(case, reply.jobs, store.saved or {"skills": [], "roles": [], "years_experience": 0})
            if result[0] == "passed" and (wrong := padding(case, reply.jobs, reply.content)):
                result = "wrong", wrong
            store.ask, cards = reply.trace.get("jobs", {}).get("ask"), [*cards, *reply.jobs]
            took = max(took, int((time.monotonic() - clock) * 1000))
            if outcome == "passed":
                outcome, problem = result
            lines += [f"  {step['text'] if step else 'upload'}: {reply.content}", *(
                f"     {c['score']}{' partial' if c['partial'] else ''}  {c['title']} | {c['location']} | {', '.join(c['matched_skills'])} | gap: {c['gap']} | {c['why']}" for c in reply.jobs)]
        print(f"\n{outcome:9} {took / 1000:5.1f}s  {case['id']}  {problem}", *lines, sep="\n", flush=True)
        return {
            "id": case["id"], "type": "jobs", "question": case["resume"].split("\n")[1] if case["resume"] else case["then"][0]["text"], "outcome": outcome, "problem": problem,
            "answer": "; ".join(f"{c['title']} ({'relevant' if c['score'] is None else c['score']})" for c in cards) or reply.content, "cards": cards,
            "profile": store.saved, "check": None, "ms": took,
        }

    results = await asyncio.gather(*(match(c) for c in cases))
    cost = await pool.fetchval(
        "select coalesce(sum(cost_usd), 0)::float from llm_calls where stage in ('resume_extract', 'rerank') and message_id is null and created_at >= $1", started
    )
    count = lambda outcome: sum(r["outcome"] == outcome for r in results)  # noqa: E731
    run = {
        "id": str(uuid4()), "kind": "jobs", "model": llm.providers[0].model_for("rerank"), "key": llm.providers[0].name,
        "created_at": started.isoformat(), "fingerprint": code, "total": len(results), "passed": count("passed"),
        "unsupported": count("unsupported"), "no_reply": count("no_reply"), "median_ms": int(statistics.median(r["ms"] for r in results)),
        "cost_usd": cost, "asked_again": 0, "results": results,
    }
    file = RESULTS / f"jobs-{started:%Y-%m-%d-%H%M%S}.json"
    file.write_text(json.dumps(run, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    await sync_runs(pool)
    await pool.close()
    print(f"\n{run['passed']} of {run['total']} on {run['model']}, ${cost:.4f}, {time.monotonic() - clock:.0f}s. Saved {file.name}")
    print("Job gate:", jobs_gate(load_runs()) or "open")


if __name__ == "__main__":
    asyncio.run(main())
