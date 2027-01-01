"""The dashboard's trace: every part of a reply has a time, and together they make up the whole. Also chat titles and where the budget went."""
import asyncio
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.chat import Chat
from app.dashboard import full_steps
from app.jobs.rank import Jobs
from app.kb import load_sections
from app.llm.client import LLM
from app.llm.quota import Quota
from app.retrieval import Retriever
from app.stages import Timed
from app.store import resume_title
from conftest import FakeProvider
from test_dashboard import GOOD, KB, judge, settings  # noqa: F401
from test_job_requests import FITS, HALF, READ, RESUME, ranked, sorted_as
from test_jobs import Board, job
from test_resume import make_pdf


def call(stage, start, ms, status="ok"):
    return {"type": "call", "stage": stage, "start_ms": start, "ms": ms, "status": status}


def work(stage, start, ms):
    return {"stage": stage, "start_ms": start, "ms": ms, "ok": True}


def times(steps):
    return {s["stage"]: s["ms"] for s in steps if s["type"] != "switch"}


def test_the_steps_of_a_question_add_up_to_its_total():
    steps = full_steps([call("classify", 100, 700), call("embed", 850, 300), call("answer", 1300, 1500)], [work("kb_search", 820, 400)], 3000, "kb")
    assert times(steps) == {"classify": 700, "embed": 300, "kb_search": 70, "answer": 1500, "check": 200, "between": 230}
    assert sum(s["ms"] for s in steps) == 3000
    assert [s["stage"] for s in steps] == ["classify", "embed", "kb_search", "answer", "check", "between"]
    assert next(s for s in steps if s["stage"] == "between")["parts"] == [[0, 100], [800, 50], [1220, 80]]


def test_the_steps_of_a_resume_add_up_to_its_total():
    steps = full_steps([call("resume_extract", 50, 1600), call("rerank", 6200, 2100)], [work("job_board", 1700, 4400)], 8400, "jobs")
    assert times(steps) == {"resume_extract": 1600, "job_board": 4400, "rerank": 2100, "between": 300}


def test_an_older_message_gets_its_search_from_the_gap():
    [_, search, *_] = full_steps([call("resume_extract", 50, 1600), call("rerank", 6350, 2000)], None, 8400, "jobs")
    assert (search["stage"], search["ms"], search["about"]) == ("job_board", 4700, True)
    [_, _, search, *_] = full_steps([call("classify", 0, 700), call("embed", 700, 300), call("answer", 1200, 900)], None, 2200, "kb")
    assert (search["stage"], search["ms"], search["about"]) == ("kb_search", 200, True)


def test_switches_overlaps_and_missing_times_do_not_break_the_steps():
    switch = {"type": "switch", "stage": "answer", "start_ms": 500}
    steps = full_steps([call("answer", 0, 500, "failed"), switch, call("answer", 400, 600)], [], 900, "kb")
    assert switch in steps and times(steps)["check"] == 0  # the calls already ran past the total
    assert full_steps([call("answer", 0, None, "reserved")], None, None, None) == [call("answer", 0, None, "reserved")]


class SlowBoard(Board):
    async def search(self, *args):
        await asyncio.sleep(0.15)
        return await super().search(*args)


async def upload(app, client, board, answers, *texts):
    llm = LLM([FakeProvider(*answers)], Quota(app.state.pool, {}), retry_delay=0)
    app.state.jobs = Jobs(llm, Timed(board, "job_board"), app.state.store)
    app.state.chat = Chat(llm, load_sections(), None, app.state.jobs)
    chat_id = (await client.post("/api/conversations")).json()["id"]
    await client.post(f"/api/conversations/{chat_id}/resume", params={"id": str(uuid4())}, content=make_pdf(RESUME))
    for text in texts:
        await client.post(f"/api/conversations/{chat_id}/messages", json={"text": text})
    return chat_id


async def title(client, chat_id):
    return (await client.get(f"/api/conversations/{chat_id}")).json()["title"]


async def test_a_job_reply_shows_the_time_on_the_job_board(app, client, judge):  # noqa: F811
    chat_id = await upload(app, client, SlowBoard(job(1, **FITS)), [READ, ranked((1, 90, []))])
    [m] = (await judge.get(f"/api/dashboard/conversations/{chat_id}")).json()["messages"]
    found = times(m["steps"])
    assert found["job_board"] >= 140 and {"resume_extract", "rerank"} <= set(found)
    assert sum(found.values()) == pytest.approx(m["ms"], abs=60)


async def test_a_question_shows_the_time_to_search_the_knowledge_base(app, client, judge):  # noqa: F811
    llm = LLM([FakeProvider(KB, GOOD)], Quota(app.state.pool, {}), retry_delay=0)
    app.state.chat = Chat(llm, load_sections(), Timed(Retriever(app.state.pool, llm), "kb_search"))
    chat_id = (await client.post("/api/conversations")).json()["id"]
    await client.post(f"/api/conversations/{chat_id}/messages", json={"text": "How many leaders join?"})
    [m] = (await judge.get(f"/api/dashboard/conversations/{chat_id}")).json()["messages"]
    assert {"classify", "kb_search", "answer", "check"} <= set(times(m["steps"]))
    assert sum(times(m["steps"]).values()) == pytest.approx(m["ms"], abs=60)


async def test_the_running_app_times_both_searches(app):
    assert isinstance(app.state.chat._retriever, Timed)


async def test_a_board_that_is_down_shows_as_a_failed_step(app, client, judge):  # noqa: F811
    from app.jobs.portal import JobsUnavailable

    class Down(Board):
        async def search(self, *args):
            raise JobsUnavailable
    chat_id = await upload(app, client, Down(), [READ])
    [m] = (await judge.get(f"/api/dashboard/conversations/{chat_id}")).json()["messages"]
    assert next(s for s in m["steps"] if s["stage"] == "job_board")["ok"] is False
    assert await title(client, chat_id) == "Uploaded a resume"  # nothing was found out about the jobs


@pytest.mark.parametrize("strong, partial, skills, text", [
    (5, 0, ["Python", "FastAPI", "RAG"], "Resume → 5 jobs (Python, FastAPI)"),
    (1, 2, ["Java"], "Resume → 1 job (Java)"),
    (0, 1, ["Python", "RAG"], "Resume → 1 partial match (Python, RAG)"),
    (0, 0, ["Python"], "Resume → no strong matches (Python)"),
    (3, 0, [], "Resume → 3 jobs"),
    (4, 0, ["Natural Language Processing", "Python"], "Resume → 4 jobs (Python)"),
])
def test_a_resume_chat_is_named_after_what_it_found(strong, partial, skills, text):
    assert resume_title([{"partial": False}] * strong + [{"partial": True}] * partial, skills) == text
    assert len(text) <= 40


async def test_an_upload_names_the_chat_and_later_questions_keep_the_name(app, client):
    chat_id = await upload(app, client, Board(job(1, **FITS), job(2, **HALF)), [READ, ranked((1, 90, []), (2, 60, [])), KB, GOOD], "What does it cost?")
    assert await title(client, chat_id) == "Resume → 1 job (Python, FastAPI)"


async def test_the_first_typed_question_names_the_chat_if_the_upload_could_not(app, client):
    from app.llm.base import ProviderError
    down = ProviderError("down", retry=False)
    chat_id = await upload(app, client, Board(), [down, KB, GOOD, KB, GOOD], "What does it cost?", "And when?")
    assert await title(client, chat_id) == "What does it cost?"


async def test_a_chat_that_began_with_a_question_keeps_its_name(app, client):
    llm = LLM([FakeProvider(KB, GOOD, READ, ranked((1, 90, [])))], Quota(app.state.pool, {}), retry_delay=0)
    app.state.jobs = Jobs(llm, Board(job(1, **FITS)), app.state.store)
    app.state.chat = Chat(llm, load_sections(), None, app.state.jobs)
    chat_id = (await client.post("/api/conversations")).json()["id"]
    await client.post(f"/api/conversations/{chat_id}/messages", json={"text": "What does it cost?"})
    await client.post(f"/api/conversations/{chat_id}/resume", params={"id": str(uuid4())}, content=make_pdf(RESUME))
    assert await title(client, chat_id) == "What does it cost?"


async def test_older_chats_get_a_name_when_the_app_starts(app, client):
    named = await upload(app, client, Board(job(1, **FITS)), [READ, ranked((1, 90, []))])
    asked = await upload(app, client, Board(), [READ], "x")
    await app.state.pool.execute("update conversations set title = 'Uploaded a resume'")
    await app.state.pool.execute("update messages set meta = '{}' where conversation_id = $1", asked)
    await app.state.store.name_old_chats()
    assert await title(client, named) == "Resume → 1 job (Python, FastAPI)"
    assert await title(client, asked) == "x"


class Key:
    def __init__(self, spent, source="the Alumnx usage page"):
        self._status = {"budget_usd": 0.55, "spent_usd": spent, "left_usd": 0.55 - spent, "stop_at_usd": 0.495, "stopped": False, "source": source, "checked_at": None}

    async def status(self):
        return dict(self._status)


async def spend(pool, provider, cost, at=None):
    await pool.execute(
        "insert into llm_calls (stage, provider, model, cost_usd, status, created_at) values ('answer', $1, 'm', $2, 'ok', $3)", provider, cost, at or datetime.now(UTC),
    )


async def test_the_budget_splits_into_app_and_eval_use(app, judge):  # noqa: F811
    await spend(app.state.pool, "alumnx", 0.04)
    await spend(app.state.pool, "groq", 0.5)  # another key
    await spend(app.state.pool, "alumnx", 0.3, datetime(2026, 12, 1, tzinfo=UTC))  # another month
    run = "insert into eval_runs (kind, model, total, passed, results, created_at) values ('kb', 'm', 33, 32, $1, $2)"
    await app.state.pool.execute(run, {"cost_usd": 0.15}, datetime.now(UTC))
    await app.state.pool.execute(run, {"cost_usd": 0.9}, datetime(2026, 12, 1, tzinfo=UTC))
    app.state.budget = Key(0.25)
    b = (await judge.get("/api/dashboard/budget")).json()
    assert b["app_usd"] == pytest.approx(0.04) and b["tests_usd"] == pytest.approx(0.21)
    assert b["app_usd"] + b["tests_usd"] == pytest.approx(b["spent_usd"])
    assert (b["eval_runs"], b["eval_runs_usd"]) == (1, pytest.approx(0.15))
    app.state.budget = Key(0.03)  # the usage page lags behind our own log
    b = (await judge.get("/api/dashboard/budget")).json()
    assert (b["app_usd"], b["tests_usd"]) == (pytest.approx(0.03), 0)
    app.state.budget = Key(0.04, "our own log")  # which knows nothing of the eval runs
    assert (await judge.get("/api/dashboard/budget")).json()["tests_usd"] is None


async def test_every_eval_run_is_listed_however_many_there_are(app, judge):  # noqa: F811
    run = "insert into eval_runs (kind, model, total, passed, results, created_at) values ($1, 'm', 8, $2, $3, now() - make_interval(hours => $4))"
    await app.state.pool.execute(run, "kb_held_out", 7, {"results": [{"id": "held"}]}, 500)
    for i in range(60):
        await app.state.pool.execute(run, "jobs", 8 if i == 0 else 7, {"results": [{"id": str(i)}], "unsupported": 0}, i)
    runs = (await judge.get("/api/dashboard/evals")).json()["runs"]
    assert len(runs) == 61
    assert next(r for r in runs if r["kind"] == "jobs")["passed"] == 8
    assert [(r["kind"], r["results"]) for r in runs if "results" in r] == [("jobs", [{"id": "0"}]), ("kb_held_out", [{"id": "held"}])]
