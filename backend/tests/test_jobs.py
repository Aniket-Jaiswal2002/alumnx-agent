"""Searching and ranking jobs. No test reaches the real job board or a real model."""
import asyncio
import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.chat import Chat, Classification, KBAnswer
from app.jobs.portal import Job, JobsClient, JobsUnavailable, ToolNotAllowed, parse
from app.jobs.rank import Jobs, Ranking, RankItem, keywords_for, wrong_level, years_asked
from app.jobs.request import Ask
from app.jobs.resume import Profile
from app.jobs.words import mentions
from app.kb import load_sections
from app.llm.base import ProviderError
from app.llm.client import LLM
from app.llm.quota import Quota
from conftest import FakeProvider
from test_resume import LINES, make_pdf

FIXTURES = Path(__file__).parent / "fixtures" / "mcp"
SECRET = "https://jobs.test/mcp/very-secret-link"
PROFILE = Profile(skills=["Python", "FastAPI", "RAG", "Docker"], years_experience=3, roles=["AI Engineer"], qualifications=["B.Tech"], summary="Builds search services.")
JOBS_ROUTE = Classification(route="jobs", category="jobs", search_query="AI Engineer", use_resume=True)


def saved(name):
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))["content"][0]["text"]


def job(n, **more):
    return Job(**({"id": f"j{n}", "title": f"AI Engineer {n}", "company": "Acme", "location": "India", "experience": "2-5 yrs",
                   "skills": ("Python", "Rag", "Kafka"), "url": f"https://alumnx.com/jobs/j{n}"} | more))


def item(n, score=80, **more):
    return RankItem(**({"job_id": f"j{n}", "score": score, "fits_request": True, "matched_skills": ["Python"], "missing_skills": [], "why": "Your Python work fits."} | more))


class Board:
    """Stands in for the job board."""

    def __init__(self, *jobs, error=None):
        self.jobs, self.error, self.asked = list(jobs), error, []

    async def search(self, resume, keywords, wide=False):
        self.asked.append((resume, keywords))
        if self.error:
            raise self.error
        return self.jobs


# --- the client

@pytest.mark.parametrize("name", ["search_jobs_by_resume", "search_jobs_by_keyword"])
def test_real_replies_are_read(name):
    jobs = parse(saved(name))
    assert len(jobs) == 10 and all(j.title and j.location and j.experience and j.url.startswith("https://alumnx.com/jobs/") for j in jobs)
    if name.endswith("resume"):
        assert (jobs[0].company, jobs[0].skills[0], jobs[0].location) == ("DataBeat", "Python", "Hyderabad, India | India")
    else:
        assert jobs[3].mode == "hybrid" and jobs[3].location == "Bengaluru, India | Chennai, India | Mumbai, India"


def test_a_job_with_a_link_to_another_site_is_left_out():
    assert parse("1. **Good** at X\n   Apply: https://alumnx.com.evil.test/jobs/1\n\n2. **Bad**\n   Apply: javascript:alert(1)") == []


class Session:
    def __init__(self, reply):
        self.reply, self.calls = reply, []

    async def call_tool(self, name, args):
        self.calls.append((name, args))
        return await self.reply(name, args)


def client(reply, seconds=5):
    session = Session(reply)

    @asynccontextmanager
    async def connect(url):
        yield session
    return JobsClient(SECRET, seconds=seconds, connect=connect), session


def text(value, is_error=False):
    return SimpleNamespace(content=[SimpleNamespace(type="text", text=value)], is_error=is_error)


async def test_post_job_is_refused_before_anything_is_sent():
    async def reply(name, args):
        raise AssertionError("sent")
    board, session = client(reply)
    for tool in ("post_job", "match_jobs", ""):
        with pytest.raises(ToolNotAllowed):
            await board._call(session, tool, {})
    assert session.calls == []


async def test_a_job_found_twice_is_one_job_with_the_details_of_both():
    async def reply(name, args):
        return text(saved(name))
    board, session = client(reply)
    jobs = await board.search("Python developer", ["AI Engineer", "Python"])
    assert len({j.url for j in jobs}) == len(jobs) == 19
    both = next(j for j in jobs if j.id == "c1763546")
    assert both.company == "dubdub" and both.mode == "hybrid"
    assert {name for name, _ in session.calls} == {"search_jobs_by_resume", "search_jobs_by_keyword"}


async def test_one_failed_search_does_not_lose_the_others():
    async def reply(name, args):
        return text("Internal error", is_error=True) if "resume" in name else text(saved(name))
    assert len(await client(reply)[0].search("x", ["AI"])) == 10


async def test_a_slow_or_broken_board_is_reported_without_the_secret_link(caplog):
    async def hang(name, args):
        await asyncio.sleep(5)

    async def fail(name, args):
        raise RuntimeError(f"cannot reach {SECRET}")
    caplog.set_level(logging.DEBUG)
    for reply in (hang, fail):
        with pytest.raises(JobsUnavailable) as e:
            await client(reply, seconds=0.1)[0].search("x", ["AI"])
        assert "secret" not in str(e.value) and e.value.__cause__ is None
    assert "secret" not in caplog.text


# --- ranking

@pytest.mark.parametrize("said, low, high", [("3-7 yrs", 3, 7), ("6+ yrs", 6, None), ("Fresher", 0, 0), ("0-3 yrs", 0, 3), ("", None, None)])
def test_experience_is_read(said, low, high):
    assert years_asked(said) == (low, high)


@pytest.fixture
def make(app, pool):
    def build(board, *replies):
        provider = FakeProvider(*replies)
        llm = LLM([provider], Quota(pool, {}), retry_delay=0, round_delay=0)
        jobs = Jobs(llm, board, app.state.store)
        app.state.jobs, app.state.chat = jobs, Chat(llm, load_sections(), jobs=jobs)
        return provider
    return build


async def upload(client, data=None, id=None):
    chat_id = (await client.post("/api/conversations")).json()["id"]
    return chat_id, await client.post(
        f"/api/conversations/{chat_id}/resume", params={"id": id or str(uuid4())}, content=data or make_pdf(LINES),
        headers={"content-type": "application/octet-stream"},
    )


async def test_an_upload_gives_ranked_jobs_and_keeps_only_the_profile(client, pool, make):
    board = Board(*(job(n) for n in range(1, 8)))
    provider = make(board, PROFILE, Ranking(items=[item(n, 50 + n * 5) for n in range(1, 7)]))
    chat_id, r = await upload(client)
    reply = r.json()
    assert reply["kind"] == "jobs" and [j["title"] for j in reply["jobs"]] == [f"AI Engineer {n}" for n in (6, 5, 4, 3, 2)]
    assert reply["jobs"][0]["matched_skills"] == ["Python", "RAG"] and reply["jobs"][0]["url"] == "https://alumnx.com/jobs/j6"
    sent = json.dumps([c["messages"] for c in provider.calls]) + json.dumps(board.asked)
    assert "FastAPI" in sent and "example.com" not in sent and "98765" not in sent and "linkedin" not in sent
    assert "TESTPERSON" not in json.dumps(board.asked)
    stored = json.dumps([dict(r) for t in ("messages", "resume_profiles", "conversations", "llm_calls") for r in await pool.fetch(f"select * from {t}")], default=str)
    assert "TESTPERSON" not in stored and "Built a document" not in stored and "Uploaded a resume" in stored
    assert [r["stage"] for r in await pool.fetch("select stage from llm_calls order by created_at")] == ["resume_extract", "rerank"]


async def test_the_same_upload_sent_twice_is_answered_once(client, make):
    provider = make(Board(job(1)), PROFILE, Ranking(items=[item(1)]))
    chat_id, first = await upload(client, id="6e1f0c2e-7f5e-4a55-9d0c-0d6e6f9f1a11")
    again = await client.post(f"/api/conversations/{chat_id}/resume", params={"id": "6e1f0c2e-7f5e-4a55-9d0c-0d6e6f9f1a11"}, content=make_pdf(LINES))
    assert again.json()["id"] == first.json()["id"] and len(provider.calls) == 2


async def test_a_bad_file_gets_a_clear_message_and_leaves_no_message_behind(client, pool, make):
    make(Board())
    _, r = await upload(client, b"MZ not a resume")
    assert r.status_code == 422 and "PDF or Word" in r.json()["detail"]
    _, r = await upload(client, b"%PDF-" + b"0" * (5 * 1024 * 1024))
    assert r.status_code == 413 and "5 MB" in r.json()["detail"]
    assert await pool.fetchval("select count(*) from messages") == 0


async def test_another_browser_cannot_upload_into_a_chat(app, client, make):
    from conftest import browser
    make(Board())
    chat_id = (await client.post("/api/conversations")).json()["id"]
    async with browser(app) as other:
        assert (await other.post(f"/api/conversations/{chat_id}/resume", params={"id": str(uuid4())}, content=b"x")).status_code == 404


async def test_a_file_that_is_not_a_resume_is_not_ranked(client, pool, make):
    board = Board(job(1))
    make(board, Profile(skills=[], years_experience=0, roles=[], qualifications=[], summary=""))
    _, r = await upload(client)
    assert "doesn't look like a resume" in r.json()["content"] and board.asked == []
    assert await pool.fetchval("select count(*) from resume_profiles") == 0


async def recommend(app, make, items, *jobs, profile=PROFILE):
    make(Board(*jobs), Ranking(items=items))
    return await app.state.jobs.recommend(profile, Ask())


async def test_the_model_cannot_invent_jobs_titles_or_skills(app, make):
    reply = await recommend(app, make, [item(9), item(1, matched_skills=["Python", "Kafka", "Rust"]), item(1)], job(1))
    [card] = reply.jobs
    assert card["title"] == "AI Engineer 1" and card["matched_skills"] == ["Python", "RAG"]  # Kafka is not in the resume, Rust in neither


async def test_an_empty_gap_stays_empty_and_reasons_read_well(app, make):
    asks = ("Python", "RAG", "Docker", "Kafka")
    reply = await recommend(app, make, [
        item(1, missing_skills=["None listed"], matched_skills=["Python", "RAG", "Docker"], why="Your Kafka fits."), item(2), item(3, missing_skills=["Kafka"]),
    ], *(job(n, skills=asks) for n in (1, 2, 3)))
    assert [j["gap"] for j in reply.jobs] == ["", "", "Kafka"]
    assert reply.jobs[0]["why"] == "It uses your skills in Python, RAG and Docker."


async def test_the_models_own_summary_is_not_evidence(app, make):
    profile = PROFILE.model_copy(update={"summary": "Did Kafka work."})
    reply = await recommend(app, make, [item(1, matched_skills=["Kafka", "Python"], why="Your Kafka work fits.")], job(1), profile=profile)
    assert reply.jobs[0]["matched_skills"] == ["Python", "RAG"] and "Kafka" not in reply.jobs[0]["why"]


async def test_a_skill_the_resume_does_not_mention_is_not_saved(client, pool, make):
    make(Board(job(1)), PROFILE.model_copy(update={"skills": ["Python", "Rust"]}), Ranking(items=[item(1)]))
    await upload(client)
    saved = (await pool.fetchval("select profile from resume_profiles"))["skills"]
    assert saved[0] == "Python" and "Rust" not in saved


async def test_skills_are_spelled_as_in_the_resume(app, make):
    reply = await recommend(app, make, [item(1, matched_skills=["Rag", "Python"])], job(1))
    assert reply.jobs[0]["matched_skills"] == ["RAG", "Python"]


async def test_a_reason_that_claims_a_missing_skill_is_replaced(app, make):
    reply = await recommend(app, make, [item(1, why="Your Kafka and Python work fits well.")], job(1))
    assert "Kafka" not in reply.jobs[0]["why"] and "Python" in reply.jobs[0]["why"]


async def test_checked_skills_decide_between_close_scores(app, make):
    """The model's own scores change a little from run to run. How many of the listed skills the person has does not."""
    reply = await recommend(app, make, [item(1, 80), item(2, 75), item(3, 78)], job(1, skills=("Go", "Kafka", "Python", "Java")), job(2, skills=("Python", "RAG")), job(3, skills=()))
    assert [(j["title"], j["partial"]) for j in reply.jobs] == [("AI Engineer 2", False), ("AI Engineer 1", False), ("AI Engineer 3", True)]  # 3 lists no skills, so nothing shows a match


async def test_weak_matches_and_wrong_levels_are_dropped(app, make):
    reply = await recommend(
        app, make, [item(1, 39), item(2, 95), item(3, 95), item(4, 70)],
        job(1), job(2, experience="10+ yrs"), job(3, title="AI Intern", experience="Fresher"), job(4, experience="Fresher"),
    )
    assert [(j["title"], j["partial"]) for j in reply.jobs] == [("AI Engineer 4", False), ("AI Engineer 1", True)]  # a wrong level is not even a partial match. A bare "Fresher" often means nobody filled it in


async def test_a_fresher_is_not_shown_a_head_of_technology_job(app, make):
    fresher = PROFILE.model_copy(update={"years_experience": 0})
    reply = await recommend(app, make, [item(1, 95), item(2)], job(1, title="Head of Technology", experience="Fresher"), job(2, experience="0-2 yrs"), profile=fresher)
    assert [j["title"] for j in reply.jobs] == ["AI Engineer 2"]


async def test_no_strong_match_is_said_plainly(app, make):
    reply = await recommend(app, make, [item(1, 10)], job(1))
    assert reply.jobs == [] and "No strong matches" in reply.content


async def test_if_only_ranking_fails_the_boards_order_is_shown(app, make):
    make(Board(*(job(n) for n in range(1, 8))), ProviderError("down", retry=False))
    reply = await app.state.jobs.recommend(PROFILE, Ask())
    assert [j["title"] for j in reply.jobs] == [f"AI Engineer {n}" for n in range(1, 6)]
    assert reply.jobs[0]["score"] is None and "job board's own order" in reply.content


async def test_when_the_board_is_down_chat_still_works(client, make):
    kb = Classification(route="kb", category="programs_fees", search_query="", use_resume=False)
    make(Board(error=JobsUnavailable()), JOBS_ROUTE, kb, KBAnswer(answerable=True, answer="Five.", quotes=[{"text": "limited to 5 leaders per cohort", "section_id": "S3.2"}], main_question_answered=True))
    chat_id = (await client.post("/api/conversations")).json()["id"]
    r = await client.post(f"/api/conversations/{chat_id}/messages", json={"text": "Find AI jobs"})
    assert "Alumnx Jobs isn't responding right now" in r.json()["content"]
    r = await client.post(f"/api/conversations/{chat_id}/messages", json={"text": "How many join the mentorship?"})
    assert r.json()["content"].startswith("Five.")


async def test_a_follow_up_uses_the_saved_profile(client, make):
    board = Board(job(1, mode="remote"))
    provider = make(board, PROFILE, Ranking(items=[item(1)]), JOBS_ROUTE.model_copy(update={"search_query": "remote"}), Ranking(items=[item(1)]))
    chat_id, _ = await upload(client)
    r = await client.post(f"/api/conversations/{chat_id}/messages", json={"text": "remote ones only?"})
    assert r.json()["jobs"] and "FastAPI" in board.asked[1][0] and "remote" in board.asked[1][1]
    assert "remote ones only?" in provider.calls[-1]["messages"][-1]["content"]
    assert "AI Engineer 1" in json.dumps(provider.calls[2]["messages"])  # sorting sees which jobs were shown


async def test_a_typed_search_needs_no_resume(client, make):
    board = Board(job(1, location="Hyderabad, India"))
    make(board, JOBS_ROUTE.model_copy(update={"search_query": "React jobs in Hyderabad", "use_resume": False}), Ranking(items=[item(1, matched_skills=["Python"])]))
    chat_id = (await client.post("/api/conversations")).json()["id"]
    r = (await client.post(f"/api/conversations/{chat_id}/messages", json={"text": "React jobs in Hyderabad"})).json()
    assert r["jobs"][0]["matched_skills"] == [] and board.asked[0] == ("React Hyderabad", ["React", "Hyderabad"])
    assert keywords_for(None, "AI Engineer in Hyderabad") == ["AI Engineer in Hyderabad", "AI", "Hyderabad"]


async def test_the_dashboard_explains_a_job_reply(app, client, make):
    app.state.settings.dashboard_passcode = "open"
    make(Board(job(1), job(2)), PROFILE, Ranking(items=[item(1), item(2, 5)]))
    chat_id, _ = await upload(client)
    await client.post("/api/dashboard/login", json={"passcode": "open"})
    [m] = (await client.get(f"/api/dashboard/conversations/{chat_id}")).json()["messages"]
    assert m["jobs"] == {"keywords": ["AI Engineer", "Python", "FastAPI", "RAG"], "found": 2, "ranked": True, "shown": 1, "partial": 0, "used_resume": True, "ask": {"topic": "", "places": [], "mode": ""}}
    assert [s["stage"] for s in m["steps"] if s["type"] == "call"] == ["resume_extract", "rerank"]


@pytest.mark.parametrize("text, skill, found", [
    ("Built with Node.js.", "Node.js", True), ("ASP.NET Core", ".NET", True), ("Python3 scripts", "Python", True), ("HTML5/CSS3", "CSS", True),
    ("Large Language Models", "LLMs", True), ("Gen AI", "Generative AI", True), ("JS, HTML", "JavaScript", True), ("C++ and C#", "C++", True),
    ("C#", "C", False), ("JavaScript", "Java", False), ("R&D work", "R", False), ("R, SQL", "R", True),
])
def test_skills_are_found_however_they_are_written(text, skill, found):
    assert mentions(text, skill) is found


async def test_a_skill_from_the_job_title_cannot_be_claimed(app, make):
    sql = PROFILE.model_copy(update={"skills": ["SQL"], "roles": ["Analyst"]})
    ml = {"title": "Machine Learning Engineer", "skills": ("Machine Learning", "SQL")}
    reply = await recommend(app, make, [item(1, matched_skills=["SQL"], why="Your machine learning experience and SQL fit this role."),
                                        item(2, 70, matched_skills=["SQL"], why="Your SQL work is used in this Machine Learning Engineer role.")], job(1, **ml), job(2, **ml), profile=sql)
    assert reply.jobs[0]["why"] == "It uses your skills in SQL." and reply.jobs[1]["why"].startswith("Your SQL work")


def test_months_are_not_years():
    assert years_asked("6 months") == (0, 1)
    assert not wrong_level(job(1, title="Lead Generation Executive", experience="Fresher"), 0)


async def test_too_many_uploads_are_stopped_before_the_file_is_read(client, make, monkeypatch):
    make(Board())
    monkeypatch.setattr("app.api.MESSAGES_PER_WINDOW", 0)
    _, r = await upload(client, b"MZ not a resume")
    assert r.status_code == 429


@pytest.mark.parametrize("years, experience, hidden", [
    (3, "5-8 yrs", True), (3, "5+ yrs", True), (3, "4-6 yrs", False), (3, "3+ yrs", False), (6, "8+ yrs", True), (0, "2+ yrs", True), (0, "0-2 yrs", False),
])
def test_jobs_that_need_clearly_more_experience_are_hidden(years, experience, hidden):
    assert wrong_level(job(1, experience=experience), years) is hidden


async def test_a_typed_search_after_a_resume_follows_the_words(client, make):
    react = job(1, title="Frontend Engineer", skills=("React", "Python"))
    board = Board(react)
    provider = make(
        board, PROFILE, Ranking(items=[item(1, fits_request=True)]), JOBS_ROUTE.model_copy(update={"search_query": "React", "use_resume": False}),
        Ranking(items=[item(1, 90, matched_skills=["Python"], why="Your Python work fits this React role.")]),
    )
    chat_id, _ = await upload(client)
    r = (await client.post(f"/api/conversations/{chat_id}/messages", json={"text": "Find React jobs"})).json()
    assert board.asked[1] == ("React", ["React"])
    assert "FastAPI" in provider.calls[-1]["messages"][-1]["content"]
    [card] = r["jobs"]
    assert (card["title"], card["score"], card["matched_skills"], card["why"]) == ("Frontend Engineer", 78, ["Python"], "It uses your skills in Python.")


async def test_contact_details_typed_into_a_search_do_not_reach_the_board(client, make):
    board = Board(job(1))
    make(board, JOBS_ROUTE.model_copy(update={"search_query": "Python jobs, mail asha@example.com", "use_resume": False}), Ranking(items=[item(1)]))
    chat_id = (await client.post("/api/conversations")).json()["id"]
    await client.post(f"/api/conversations/{chat_id}/messages", json={"text": "Python jobs, mail asha@example.com"})
    assert "Python" in json.dumps(board.asked) and "asha" not in json.dumps(board.asked)


async def test_a_typed_search_never_claims_a_match_the_listing_does_not_show(app, make):
    hr = job(1, title="HR Partner", skills=("Hiring",), location="Mumbai, India")
    unlisted = job(2, title="Software Engineer", skills=())
    make(Board(hr, unlisted, job(3, skills=("React.js",))), Ranking(items=[
        item(1, 45, why="Your work fits."), item(2, 60, why="Your work fits."), item(3, 90, why="Your work fits."),
    ]))
    reply = await app.state.jobs.recommend(None, Ask("React"))
    assert [(j["title"], j["why"]) for j in reply.jobs] == [
        ("AI Engineer 3", "The listing mentions React."), ("Software Engineer", "The listing doesn't mention React, so check its details."),
    ]
