import json
import time

import pytest

from app import dashboard
from app.retrieval import Retriever
from app.chat import Chat, Classification, KBAnswer
from app.kb import load_sections
from app.llm.base import Overloaded, ProviderError, Usage
from app.llm.client import LLM
from app.llm.quota import Quota
from conftest import FakeProvider, browser, fake_groq

KB = Classification(route="kb", category="programs_fees", search_query="", use_resume=False)
GOOD = KBAnswer(answerable=True, answer="Five leaders.", quotes=[{"text": "limited to 5 leaders per cohort", "section_id": "S3.2"}], main_question_answered=True)
INVENTED = KBAnswer(answerable=True, answer="Fifty leaders.", quotes=[{"text": "limited to 50 leaders per cohort", "section_id": "S3.2"}], main_question_answered=True)
DOWN = ProviderError("down", retry=False)
PAGES = ["summary", "conversations", "conversations/00000000-0000-0000-0000-000000000000", "evals"]


@pytest.fixture
def settings(settings):
    dashboard.wrong_tries.clear()
    return settings.model_copy(update={"dashboard_passcode": "open sesame ₹"})


@pytest.fixture
async def judge(app):
    async with browser(app) as c:
        assert (await c.post("/api/dashboard/login", json={"passcode": "open sesame ₹"})).status_code == 200
        yield c


async def talk(app, client, *turns, search=False):
    """Each turn is (text, results for the first model, results for the second)."""
    chat_id = (await client.post("/api/conversations")).json()["id"]
    for text, first, second in turns:
        llm = LLM([FakeProvider(*first), fake_groq(*second)], Quota(app.state.pool, {}), retry_delay=0, round_delay=100)
        app.state.chat = Chat(llm, load_sections(), Retriever(app.state.pool, llm) if search else None)
        await client.post(f"/api/conversations/{chat_id}/messages", json={"text": text})
    return chat_id


@pytest.mark.parametrize("page", PAGES)
async def test_every_page_needs_the_passcode(client, page):
    assert (await client.get(f"/api/dashboard/{page}")).status_code == 401
    client.cookies.set("dash", "forged")
    assert (await client.get(f"/api/dashboard/{page}")).status_code == 401


async def test_five_wrong_passcodes_lock_that_visitor_out(client):
    for _ in range(5):
        assert (await client.post("/api/dashboard/login", json={"passcode": "no"})).status_code == 401
    assert (await client.post("/api/dashboard/login", json={"passcode": "open sesame ₹"})).status_code == 429


async def test_logging_out_shuts_the_dashboard_and_logging_in_opens_it_again(judge):
    pages = [p for p in PAGES if "0000" not in p]
    assert [(await judge.get(f"/api/dashboard/{p}")).status_code for p in pages] == [200] * 3
    assert (await judge.post("/api/dashboard/logout")).status_code == 200
    assert "dash" not in judge.cookies
    assert [(await judge.get(f"/api/dashboard/{p}")).status_code for p in PAGES] == [401] * 4
    assert (await judge.post("/api/dashboard/logout")).status_code == 200  # twice does no harm
    assert (await judge.post("/api/dashboard/login", json={"passcode": "open sesame ₹"})).status_code == 200
    assert (await judge.get("/api/dashboard/evals")).status_code == 200


async def test_a_login_lasts_12_hours(judge, monkeypatch):
    now = time.time()
    monkeypatch.setattr("itsdangerous.timed.time.time", lambda: now + 12 * 3600 - 60)
    assert (await judge.get("/api/dashboard/evals")).status_code == 200
    monkeypatch.setattr("itsdangerous.timed.time.time", lambda: now + 12 * 3600 + 60)
    assert (await judge.get("/api/dashboard/evals")).status_code == 401


async def test_a_changed_passcode_signs_everyone_out(app, judge):
    app.state.settings.dashboard_passcode = "new"
    assert (await judge.get("/api/dashboard/summary")).status_code == 401


async def test_without_a_passcode_the_dashboard_stays_shut(app, client):
    app.state.settings.dashboard_passcode = ""
    r = await client.post("/api/dashboard/login", json={"passcode": ""})
    assert r.status_code == 503


async def test_with_no_data_the_summary_is_all_zeros(judge):
    s = (await judge.get("/api/dashboard/summary")).json()
    assert s["totals"] == {
        "conversations": 0, "messages": 0, "tokens": 0, "cost_usd": 0, "avg_ms": 0,
        "blocked": 0, "fallbacks": 0, "timeouts": 0, "busy": 0,
    }
    assert s["stages"] == [] and s["reasons"] == []


async def test_the_summary_counts_messages_and_its_parts_add_up(app, client, judge):
    await talk(
        app, client,
        ("good", [(KB, Usage(1000, 0, 100)), (GOOD, Usage(8000, 0, 200))], []),
        ("blocked", [KB, INVENTED, INVENTED], []),
        ("switched", [KB, Overloaded("x")], [GOOD]),
        ("zebra quantum", [DOWN, DOWN], [DOWN, DOWN]),
    )
    s = (await judge.get("/api/dashboard/summary")).json()
    t = s["totals"]
    assert (t["conversations"], t["messages"], t["blocked"], t["fallbacks"], t["timeouts"], t["busy"]) == (1, 4, 1, 2, 0, 1)
    assert sum(x["cost_usd"] for x in s["stages"]) == pytest.approx(t["cost_usd"]) and t["cost_usd"] > 0
    assert sum(x["tokens"] for x in s["stages"]) == t["tokens"]
    assert sum(d["messages"] for d in s["days"]) == 4
    assert {(r["reason"], r["count"]) for r in s["reasons"]} >= {("overloaded", 1)}


async def test_a_timeout_is_counted(app, client, judge):
    await talk(app, client, ("slow", [KB, GOOD], []))
    await app.state.pool.execute("update llm_calls set status = 'failed', error = 'timeout' where stage = 'answer'")
    assert (await judge.get("/api/dashboard/summary")).json()["totals"]["timeouts"] == 1


async def test_conversations_can_be_filtered_by_what_went_wrong(app, client, judge):
    good = await talk(app, client, ("good", [KB, GOOD], []))
    bad = await talk(app, client, ("blocked", [KB, INVENTED, INVENTED], []))

    async def ids(only=""):
        return [c["id"] for c in (await judge.get(f"/api/dashboard/conversations?only={only}")).json()]

    assert await ids() == [bad, good]
    assert await ids("blocked") == [bad]
    assert await ids("fallbacks") == [] and await ids("busy") == []
    assert (await judge.get("/api/dashboard/conversations?only=drop table")).status_code == 422
    [first, _] = (await judge.get("/api/dashboard/conversations")).json()
    assert (first["title"], first["messages"], first["blocked"]) == ("blocked", 1, 1)


async def test_a_message_opens_into_its_full_trace(app, client, judge):
    chat_id = await talk(app, client, ("How many leaders join?", [KB, Overloaded("x")], [(GOOD, Usage(7000, 6900, 90))]), search=True)
    found = (await judge.get(f"/api/dashboard/conversations/{chat_id}")).json()
    [m] = found["messages"]
    assert (m["question"], m["reply"].split("\n")[0], m["route"], m["answered_by"]) == ("How many leaders join?", "Five leaders.", "kb", "model")
    assert m["sources"] == [{"id": "S3.2", "title": "Personalised AI Mentorship for Senior Professionals", "quotes": ["limited to 5 leaders per cohort"]}]
    assert (m["check"]["result"], m["check"]["reason"]) == ("passed", "quote_found")
    assert m["search"]["by"] == "keywords only" and "S3.2" in [c["id"] for c in m["search"]["chunks"]]
    models = [s for s in m["steps"] if s["type"] != "work"]
    steps = [(s["type"], s["stage"], s.get("model") or s["to_model"], s.get("status") or s["reason"]) for s in models]
    assert steps == [
        ("call", "classify", "gemini-helium", "ok"), ("call", "answer", "gemini-helium", "failed"),
        ("switch", "answer", "openai/gpt-oss-120b", "overloaded"), ("call", "answer", "openai/gpt-oss-120b", "ok"),
    ]
    last = models[-1]
    assert (last["input_tokens"], last["cached_tokens"], last["output_tokens"]) == (7000, 6900, 90) and last["ms"] >= 0
    assert sum(s.get("cost_usd", 0) for s in m["steps"]) == pytest.approx(m["cost_usd"])
    assert models[1]["error"] == "overloaded"


async def test_an_unknown_conversation_is_404(judge):
    assert (await judge.get(f"/api/dashboard/{PAGES[2]}")).status_code == 404


async def test_eval_runs_come_newest_first_with_their_failures(app, judge):
    for day, passed in (("28", 20), ("29", 29)):
        run = {
            "created_at": f"2026-12-{day}T10:00:00+00:00", "unsupported": 0, "asked_again": 2, "median_ms": 4000, "cost_usd": 0.03,
            "results": [{"id": "a", "question": "Q?", "outcome": "wrong", "problem": "P"}, {"id": "b", "outcome": "passed"}],
        }
        await app.state.pool.execute(
            "insert into eval_runs (kind, model, total, passed, results, created_at) values ('kb', 'm', 30, $1, $2, $3::text::timestamptz)",
            passed, run, run["created_at"],
        )
    e = (await judge.get("/api/dashboard/evals")).json()
    assert [r["passed"] for r in e["runs"]] == [29, 20]
    assert "results" not in e["runs"][1] and [r["id"] for r in e["runs"][0]["results"]] == ["a", "b"]
    assert "limits" not in json.dumps(e)
