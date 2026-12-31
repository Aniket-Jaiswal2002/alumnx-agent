"""Problems found with a real resume on the live app: false gaps, wrong level, scores without a resume, and follow-ups."""
from uuid import uuid4

import pytest

from app.chat import Chat, Classification, KBAnswer
from app.jobs.rank import Jobs, Ranking, RankItem, level, wrong_level
from app.jobs.request import Ask, understand
from app.jobs.resume import Profile
from app.jobs.words import false_claims, has_skill, lacks_skill
from app.kb import load_sections
from app.llm.client import LLM
from app.llm.quota import Quota
from conftest import FakeProvider
from test_jobs import Board, job
from test_resume import make_pdf

RESUME = [
    "TESTPERSON", "AI Engineer", "Skills", "Python, FastAPI, RAG, LangChain", "Projects",
    "Built agents with the Model Context Protocol (MCP) and measured them with agent evaluation.", "Search over documents with FAISS.",
]
READ = Profile(skills=["Python", "FastAPI", "RAG", "LangChain"], years_experience=0, roles=["AI Engineer"], qualifications=[], summary="")


def sorted_as(query, use_resume):
    return Classification(route="jobs", category="jobs", search_query=query, use_resume=use_resume)


def ranked(*items):
    """(number, score, missing skills)"""
    return Ranking(items=[
        RankItem(job_id=f"j{n}", score=score, fits_request=True, matched_skills=[], missing_skills=missing, why="Your Python work is used here.")
        for n, score, missing in items
    ])


@pytest.fixture
def talk(app, client, pool):
    async def run(board, replies, *texts, resume=True):
        provider = FakeProvider(*replies)
        llm = LLM([provider], Quota(pool, {}), retry_delay=0, round_delay=0)
        app.state.jobs = Jobs(llm, board, app.state.store)
        app.state.chat = Chat(llm, load_sections(), jobs=app.state.jobs)
        chat, out = (await client.post("/api/conversations")).json()["id"], []
        if resume:
            r = await client.post(f"/api/conversations/{chat}/resume", params={"id": str(uuid4())}, content=make_pdf(RESUME))
            out.append(r.json())
        for text in texts:
            out.append((await client.post(f"/api/conversations/{chat}/messages", json={"text": text})).json())
        return out, provider
    return run


def titles(reply):
    return [j["title"] for j in reply["jobs"]]


ENTRY = {"experience": "0-2 yrs"}


async def test_a_gap_is_never_a_skill_in_the_resume(talk):
    asks = ("Python", "MCP", "evaluation", "Vector Databases", "Kubernetes")
    [up, again], _ = await talk(
        Board(job(1, skills=asks, **ENTRY)),
        [READ, ranked((1, 80, ["MCP", "evaluation", "Vector Databases", "Kubernetes"])), sorted_as("", True), ranked((1, 80, ["MCP", "evaluation", "Vector Databases"]))],
        "show me jobs for my resume",
    )
    assert up["jobs"][0]["gap"] == "Kubernetes"
    assert again["jobs"][0]["gap"] == ""  # the file is gone by now, so the profile has to know
    assert {"MCP", "FAISS"} <= set(again["jobs"][0]["matched_skills"])


async def test_a_gap_is_only_a_skill_the_job_asks_for(talk):
    [up], _ = await talk(Board(job(1, skills=("Python", "Kafka"), **ENTRY)), [READ, ranked((1, 80, ["Located in Pune", "5 years of experience", "Rust"]))])
    assert up["jobs"][0]["gap"] == ""


HEAD = {"title": "Head of Technology – Agentic AI", "experience": "Fresher"}


async def test_a_typed_search_is_scored_against_the_resume_on_file(talk):
    [_, found], provider = await talk(
        Board(job(1, **HEAD), job(2, **ENTRY), job(3, skills=("Go",), **ENTRY)),
        [READ, ranked((2, 80, [])), sorted_as("AI Engineer", False), ranked((1, 90, []), (2, 90, []), (3, 100, []))], "Find ai engineering job",
    )
    assert titles(found) == ["AI Engineer 2", "AI Engineer 3"]  # no head of technology for someone early in their career
    assert found["jobs"][0]["matched_skills"] and found["jobs"][1]["score"] <= 50  # no skill in common, so no high score
    assert "FastAPI" in provider.calls[-1]["messages"][-1]["content"]


async def test_without_a_resume_there_is_no_match_score(talk):
    [found], _ = await talk(Board(job(1), job(2, **HEAD)), [sorted_as("AI Engineer", False), ranked((1, 100, ["Kafka"]), (2, 90, []))], "Find AI Engineer jobs", resume=False)
    assert [(j["score"], j["relevant"], j["gap"], j["matched_skills"]) for j in found["jobs"]] == [(None, True, "", [])] * 2
    assert found["jobs"][1]["experience"] == ""  # the board says "Fresher" when nobody filled in a level


@pytest.mark.parametrize("use_resume, query", [(True, "Gurugram"), (False, "ai engineering gurugram"), (False, "Gurugram")])
async def test_only_in_a_place_keeps_the_resume_and_filters_in_code(talk, use_resume, query):
    """The same words must give the same search, whatever the model made of them."""
    board = Board(job(1, location="Pune, India", **ENTRY), job(2, location="Gurugram, India", **ENTRY), job(3, location="Noida, India | Gurgaon, India", **ENTRY))
    [_, found], provider = await talk(board, [READ, ranked((1, 90, [])), sorted_as(query, use_resume), ranked((1, 95, []), (2, 80, []), (3, 85, []))], "Only in gurugram")
    assert sorted(titles(found)) == ["AI Engineer 2", "AI Engineer 3"] and all(j["score"] for j in found["jobs"])
    assert "FastAPI" in board.asked[1][0] and {"Gurugram", "Gurgaon"} <= set(board.asked[1][1])
    assert "Pune" not in provider.calls[-1]["messages"][-1]["content"]


async def test_a_new_skill_changes_the_search_and_a_place_then_narrows_it(talk):
    board = Board(job(1, title="React Developer", skills=("React",), location="Pune, India", **ENTRY))
    [_, react, pune, mine], _ = await talk(
        board, [READ, ranked((1, 80, [])), sorted_as("React", False), ranked((1, 20, ["React"])), sorted_as("Pune", True), ranked((1, 20, ["React"])),
                sorted_as("", True), ranked((1, 80, []))], "Find React jobs", "only in Pune", "jobs that fit my resume",
    )
    assert board.asked[1] == ("React", ["React"]) and titles(react) and react["jobs"][0]["gap"] == "React"
    assert "React" in board.asked[2][1] and "Pune" in board.asked[2][1] and titles(pune)
    assert "FastAPI" in board.asked[3][0] and "Pune" not in board.asked[3][1]


async def test_no_job_in_the_place_is_said_plainly(talk):
    [_, found], provider = await talk(Board(job(1, location="Pune, India", **ENTRY)), [READ, ranked((1, 90, [])), sorted_as("Gurugram", True)], "Only in Gurugram")
    assert found["jobs"] == [] and "Gurugram" in found["content"] and not provider.queue


async def test_an_answer_with_a_gap_ends_with_how_to_ask_the_team(talk):
    kb = Classification(route="kb", category="founder_company", search_query="office in Mumbai", use_resume=False)
    section = next(s for s in load_sections().values() if "Hyderabad" in s.text)
    line = next(x for x in section.text.splitlines() if "Hyderabad" in x and len(x.split()) >= 5)
    said = "The knowledge base lists only our Hyderabad office and doesn't mention Mumbai."
    [r], _ = await talk(Board(), [kb, KBAnswer(answerable=True, answer=said, section_ids=[section.id], quote=" ".join(line.split()[:12]))], "Do you have an office in Mumbai?", resume=False)
    assert r["kind"] == "answer" and r["content"].startswith(said) and "support@alumnx.com" in r["content"].removeprefix(said)


REACT_PUNE = Ask("React", ("Pune",))


@pytest.mark.parametrize("text, query, narrows, last, want", [
    ("Only in Gurugram", "Gurugram", True, Ask(), Ask("", ("Gurugram",))),
    ("only ones in gurgaon", "AI jobs Gurgaon", False, Ask(), Ask("", ("Gurugram",))),
    ("what about Bangalore?", "Bengaluru", True, REACT_PUNE, Ask("React", ("Bengaluru",))),
    ("remote ones only", "React remote", True, REACT_PUNE, Ask("React", (), "remote")),
    ("Find React jobs", "React", False, Ask("", ("Pune",)), Ask("React")),
    ("Find React jobs", "React", True, Ask(), Ask("React")),
    ("Find ai engineering job", "AI Engineer", False, Ask(), Ask("AI Engineer")),
    ("Python jobs in Delhi NCR", "Python jobs in Delhi NCR", False, Ask(), Ask("Python", ("Delhi", "Gurugram", "Noida"))),
    ("jobs that fit my resume", "", True, REACT_PUNE, Ask()),
    ("only at startups", "startups", True, REACT_PUNE, REACT_PUNE),
    ("Find data analyst jobs", "", False, Ask(), Ask("data analyst")),
])
def test_requests_are_understood_the_same_way_every_time(text, query, narrows, last, want):
    assert understand(text, query, narrows, last) == want


@pytest.mark.parametrize("years, title, board_says, hidden", [
    (0, "Head of Technology", "Fresher", True), (3, "Head of Technology", "Fresher", True), (1, "Lead AI Engineer", "Fresher", True), (1, "Senior AI Engineer", "1-3 yrs", True),
    (2, "Principal Engineer", "", True), (2, "Engineering Director", "", True), (2, "AI Engineering Manager", "2-10 yrs", True), (2, "Solutions Architect", "", True),
    (6, "Senior Engineer", "5+ yrs", False), (9, "Head of AI", "", False), (0, "Associate AI Engineer", "0-2 yrs", False), (0, "Product Manager Intern", "Fresher", False),
])
def test_a_title_tells_the_level(years, title, board_says, hidden):
    assert wrong_level(job(1, title=title, experience=board_says), years) is hidden


def test_a_senior_job_is_shown_if_they_ask_for_it_and_a_product_manager_sees_their_own_role():
    assert not wrong_level(job(1, title="Senior AI Engineer", experience=""), 1, request="Senior AI Engineer")
    assert not wrong_level(job(1, title="Product Manager", experience=""), 2, roles="Product Manager")


def test_the_boards_fresher_label_needs_the_title_to_agree():
    assert level(job(1, title="AI Engineer", experience="Fresher")) == "" and level(job(1, title="AI Intern", experience="Fresher")) == "Fresher"


@pytest.mark.parametrize("resume, skill, has, gap", [
    ("FAISS", "Vector Databases", True, False), ("Model Context Protocol", "MCP", True, False), ("Agent Evaluation", "evaluation", True, False),
    ("Agent Evaluation , LLMs", "LLM evaluation", False, False), ("TypeScript", "JavaScript / TypeScript", True, False),
    ("Retrieval-Augmented Generation", "Rag", True, False), ("Python", "Kubernetes", False, True), ("Java", "JavaScript", False, True), ("CI/CD", "CI/CD", True, False),
    ("RAG , LangChain", "Generative AI", True, False), ("React", "AI", False, False), ("React", "Coding Fundamentals", False, False), ("React", "Data Engineering", False, True),
])
def test_matches_and_gaps_use_the_same_names(resume, skill, has, gap):
    assert has_skill(resume, skill) is has and lacks_skill(resume, skill) is gap


def test_a_reason_may_still_only_claim_what_the_resume_says():
    assert false_claims("Your vector databases work fits.", "AI Engineer", {"Vector Databases"}, "FAISS , Python") == ["Vector Databases"]


async def test_a_job_that_lists_no_skills_cannot_score_high(talk):
    [up], _ = await talk(Board(job(1, title="Backend Engineer", skills=(), **ENTRY)), [READ, Ranking(items=[
        RankItem(job_id="j1", score=100, fits_request=True, matched_skills=["Python"], missing_skills=[], why="You are a strong candidate for this role."),
    ])])
    [card] = up["jobs"]
    assert card["score"] == 50 and card["matched_skills"] == [] and "strong candidate" not in card["why"]
