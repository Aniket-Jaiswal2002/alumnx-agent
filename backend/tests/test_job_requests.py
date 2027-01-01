"""Problems found with a real resume on the live app: false gaps, wrong level, scores without a resume, and follow-ups."""
from uuid import uuid4

import pytest

from app.chat import Chat, Classification, KBAnswer
from app.jobs import words
from app.jobs.portal import Job
from app.jobs.rank import Jobs, Ranking, RankItem, blend, level, other_field, wrong_level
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
    """The strong ones."""
    return [j["title"] for j in reply["jobs"] if not j["partial"]]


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
    assert titles(found) == ["AI Engineer 2"]  # no head of technology for someone early in their career, and nothing without a skill in common
    assert found["jobs"][0]["matched_skills"]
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
    board = Board(job(1, title="React Developer", skills=("React", "Python"), location="Pune, India", **ENTRY))
    [_, react, pune, mine], _ = await talk(
        board, [READ, ranked((1, 80, [])), sorted_as("React", False), ranked((1, 80, ["React"])), sorted_as("Pune", True), ranked((1, 80, ["React"])),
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
    [r], _ = await talk(Board(), [kb, KBAnswer(answerable=True, answer=said, quotes=[{"text": " ".join(line.split()[:12]), "section_id": section.id}], main_question_answered=False)], "Do you have an office in Mumbai?", resume=False)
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
    ("only at startups", "startups", True, REACT_PUNE, REACT_PUNE), ("jobs in finance", "finance", False, Ask(), Ask("finance")),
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
    assert up["jobs"] == [] and blend(100, job(1, title="Backend Engineer", skills=()), READ) == 50


# --- found by the review

@pytest.mark.parametrize("text", ["I just want jobs that fit my profile, call me on +91 98765 43210", "just send matching jobs to asha.k@example.com"])
@pytest.mark.parametrize("use_resume", [True, False])
async def test_contact_details_in_a_message_never_reach_the_board(talk, text, use_resume):
    board = Board(job(1))
    _, provider = await talk(board, [sorted_as("", use_resume), ranked((1, 80, []))], text, resume=False)
    assert board.asked and not any(x in str(board.asked) for x in ("98765", "asha", "contact"))
    assert not any(x in str(c["messages"]) for c in provider.calls for x in ("98765", "asha"))


@pytest.mark.parametrize("text, query, want", [
    ("How about Hyderabad?", "Hyderabad", Ask("React", ("Hyderabad",))), ("what about Hyderabad then", "", Ask("React", ("Hyderabad",))),
    ("anything in NCR?", "", Ask("React", ("Delhi", "Gurugram", "Noida"))), ("Hyderabad mein jobs dikhao", "Hyderabad", Ask("React", ("Hyderabad",))),
    ("Pune wale", "Pune", REACT_PUNE), ("jobs anywhere", "", Ask("React")), ("only in Mumbai please, thanks", "Mumbai", Ask("React", ("Mumbai",))),
    ("Suggest jobs according to my resume", "", Ask()), ("What jobs fit me?", "", Ask()), ("jobs matching my experience", "", Ask()), ("show the best jobs for me", "", Ask()),
    ("jobs in Pune for freshers", "freshers Pune", REACT_PUNE), ("Only in Gurgoan", "Gurugram", Ask("React", ("Gurugram",))), ("Only in Hydrabad", "", Ask("React", ("Hyderabad",))),
    ("Only in Nashik", "Nashik", Ask("React", ("Nashik",))), ("only in Xanadu", "Xanadu", Ask("React", ("Xanadu",))), ("only in the UK", "UK", Ask("React", ("United Kingdom",))),
    ("only in the US", "US", Ask("React", ("United States",))), ("show us more", "", REACT_PUNE),
    ("only Python jobs", "Python", Ask("Python", ("Pune",))), ("just show me Java jobs", "Java", Ask("Java", ("Pune",))), ("only senior ones", "senior", REACT_PUNE),
    ("only React ones in Noida", "React Noida", Ask("React", ("Noida",))), ("Find pyhton jobs", "Python", Ask("Python")),
])
@pytest.mark.parametrize("narrows", [True, False])
def test_everyday_words_never_become_a_search(text, query, want, narrows):
    assert understand(text, query, narrows, REACT_PUNE) == want


@pytest.mark.parametrize("resume, skill", [
    ("AWS", "Amazon Web Services"), ("Amazon Web Services", "AWS"), ("GCP", "Google Cloud Platform"), ("Google Cloud", "GCP"), ("NLP", "Natural Language Processing"),
    ("CI/CD", "CICD"), ("Power BI", "PowerBI"), ("RESTful APIs", "REST APIs"), ("scikit-learn", "sklearn"), ("Fine-tuning", "Finetuning"), ("PostgreSQL", "SQL"), ("MySQL", "SQL"),
    ("PySpark", "Spark"), ("Machine Learning", "AI/ML"), ("Machine Learning", "ML Algorithms"), ("LLMOps", "LLM Operations"), ("RAG", "RAG pipelines"), ("MCP", "MCP Servers"),
    ("AWS", "AWS/Azure"), ("Python", "Python/Java"),
])
def test_other_spellings_are_not_gaps(resume, skill):
    assert not lacks_skill(resume, skill)


@pytest.mark.parametrize("resume, skill", [("CI/CD", "UI/UX"), ("Data Visualization", "Data Pipelines"), ("Java", "JavaScript"), ("Machine Learning", "Kubernetes")])
def test_real_gaps_stay(resume, skill):
    assert lacks_skill(resume, skill)


async def test_everyday_words_in_a_resume_are_not_skills():
    from app.jobs.resume import extract_profile

    class Says:
        async def complete(self, *_, **__):
            return Profile(skills=["Excel", "React"], years_experience=2, roles=["Marketing Executive"], qualifications=[], summary="")
    text = "Excel. Campaigns for the next quarter, multi-node cluster. Able to react quickly. HVAC airflow design. Microsoft Certified Professional (MCP). Employee performance evaluation."
    assert (await extract_profile(Says(), text)).skills == ["Excel"]
    real = "ReactJS, NextJS and Node.js. Apache Airflow. An MCP server. LLM evaluation."
    assert {"React", "Next.js", "Node.js", "Airflow", "MCP", "LLM Evaluation"} <= set((await extract_profile(Says(), real)).skills)


@pytest.mark.parametrize("title, why, proven", [
    ("Java (Spring Boot) Developer", "Your Java experience fits this role.", "Python"), ("Python, Django Developer", "Your Python work fits.", "Go"),
    ("AI Engineer", "Your Kubernetes and Docker work fits.", "Python"),
])
def test_claims_are_checked_against_every_known_skill(title, why, proven):
    assert false_claims(why, title, {"Java", "Python"}, proven)


async def test_a_skill_seen_only_during_the_upload_is_remembered(talk, pool):
    """Zephyr is on no list of ours. The job board named it while the file was still open."""
    RESUME.append("Firmware on Zephyr.")
    try:
        board = Board(job(1, skills=("Python", "Zephyr"), location="Pune, India", **ENTRY))
        [up, later], _ = await talk(board, [READ, ranked((1, 80, ["Zephyr"])), sorted_as("Pune", True), ranked((1, 80, ["Zephyr"]))], "Only in Pune")
    finally:
        RESUME.pop()
    assert up["jobs"][0]["gap"] == later["jobs"][0]["gap"] == ""


async def test_a_profile_saved_before_today_shows_no_gaps(talk, pool, app, client):
    """Those kept only 15 skills, so a gap can't be trusted."""
    [_], provider = await talk(Board(job(1, skills=("Python", "Kafka"), **ENTRY)), [READ, ranked((1, 80, ["Kafka"]))])
    await pool.execute("update resume_profiles set profile = profile - 'also'")
    provider.queue += [sorted_as("", True), ranked((1, 80, ["Kafka"]))]
    chat = await pool.fetchval("select conversation_id from resume_profiles")
    r = (await client.post(f"/api/conversations/{chat}/messages", json={"text": "jobs that fit my resume"})).json()
    assert r["jobs"][0]["gap"] == ""


async def test_a_long_list_keeps_the_jobs_that_were_asked_for(talk):
    many = [job(n, location="Pune, India", skills=("Python", "RAG"), **ENTRY) for n in range(1, 26)]
    react = job(99, title="React Developer", skills=("React", "Python"), location="Pune, India", **ENTRY)
    [_, found], _ = await talk(Board(*many, react), [READ, ranked((1, 80, [])), sorted_as("React Pune", False), ranked((99, 90, ["React"]))], "Find React jobs in Pune")
    assert titles(found) == ["React Developer"]


@pytest.mark.parametrize("answer", [
    "The knowledge base has no information about Mumbai.", "That is not in the knowledge base.", "It doesn't include details of a refund.", "It does not provide a date.",
    "It doesn't have details on that.", "It makes no mention of Mumbai.", "It doesn’t actually mention Mumbai.", "Knowledge base mein Mumbai ka zikr nahi hai.",
])
def test_every_way_of_admitting_a_gap_gets_the_contact_line(answer):
    from app.chat import with_contact
    assert "support@alumnx.com" in with_contact(answer)
    assert with_contact("The fee is ₹20,060. You do not need AI experience.").endswith("experience.")


@pytest.mark.parametrize("title", ["Tech Leader", "Snr Engineer", "Engineering Mgr", "Graduate Program Manager", "Internship Program Director"])
def test_other_senior_titles_are_dropped_too(title):
    assert wrong_level(job(1, title=title, experience="Fresher"), 1)


async def test_a_job_title_is_not_a_skill(talk):
    python, role = READ.model_copy(update={"skills": ["Python"]}), job(1, title="Platform Role", skills=("AI",), **ENTRY)
    [up], _ = await talk(Board(role), [python, ranked((1, 100, []))])
    assert up["jobs"] == [] and blend(100, role, python) <= 50


# --- contact details typed in chat. Each test reads exactly what the job board was sent.

CONTACTS = [
    "9876543210", "98765 43210", "98765-43210", "987 654 3210", "987-654-3210", "9 8 7 6 5 4 3 2 1 0", "9-8-7-6-5-4-3-2-1-0", "09876543210", "(98765) 43210", "98765.43210",
    "+919876543210", "+91 98765 43210", "+91-98765-43210", "+91-9876543210", "(+91) 98765 43210", "+91 987 654 3210", "0091 98765 43210", "+91  98765  43210", "+91 98765 – 43210",
    "asha@example.com", "asha.k+jobs@example.co.in", "ASHA_K@Example.COM", "<asha@example.com>", "mailto:asha@example.com",
]
SENTENCES = [
    "Find Python jobs in Pune, call me on {} after 6 pm", "{} is my contact, find Python jobs in Pune", "Find Python jobs in Pune {}",
    "I just want jobs that fit my profile, reach me at {}, thanks", "only in Pune ({})", "Python jobs in Pune.My contact:{}.Please hurry",
]


def leaked(contact, sent):
    """Any part of the contact detail that could identify someone, however it is spaced."""
    sent = str(sent).lower()
    if any(c.isalpha() for c in contact):
        return any(part in sent for part in ("asha", "example.co"))
    ours = ("after 6 pm", "0 years of experience")  # the only other digits: from the message, and from the saved resume
    for phrase in ours:
        sent = sent.replace(phrase, "")
    return any(c.isdigit() for c in sent)


@pytest.mark.parametrize("contact", CONTACTS)
async def test_no_contact_detail_typed_in_chat_reaches_the_board(app, pool, contact):
    """Every sentence, whether the model repeats the detail or not, before and after a resume, with and without a model to sort it."""
    for sentence in SENTENCES:
        text = sentence.format(contact)
        for profile in (None, READ.model_dump() | {"also": []}):
            for query in ("", "Python", text, f"Python {contact}"):
                for use_resume in (True, False):
                    board = Board(job(1, location="Pune, India", **ENTRY))
                    provider = FakeProvider(ranked((1, 80, [])))
                    jobs = Jobs(LLM([provider], Quota(pool, {}), retry_delay=0, round_delay=0), board, Remembers(profile))
                    await jobs.search(text, query, use_resume, None, message_id=None)
                    assert board.asked, text
                    assert not leaked(contact, board.asked), (text, query, use_resume, board.asked)
                    assert not leaked_to_model(contact, provider), (text, query)


def leaked_to_model(contact, provider):
    sent = " ".join(m["content"] for c in provider.calls for m in c["messages"][1:]).lower()
    digits = "".join(c for c in contact if c.isdigit())[-10:]
    return ("asha" in sent) if any(c.isalpha() for c in contact) else digits in "".join(c for c in sent if c.isdigit())


class Remembers:
    def __init__(self, profile):
        self._profile = profile

    async def profile(self, _):
        return dict(self._profile) if self._profile else None

    async def last_ask(self, _):
        return {"topic": "Python", "places": [], "mode": ""}


@pytest.mark.parametrize("contact", ["+91 98765 43210", "98765-43210", "asha@example.com"])
async def test_no_contact_detail_reaches_the_board_through_the_real_chat(talk, contact):
    """The same through the chat API, with a resume on file, and again when no model can sort the message."""
    board = Board(job(1, location="Pune, India", **ENTRY))
    text = f"Find Python jobs in Pune, call me on {contact} after 6 pm"
    _, provider = await talk(board, [READ, ranked((1, 80, [])), sorted_as(text, False), ranked((1, 80, []))], text)
    assert len(board.asked) == 2 and not leaked(contact, board.asked[1])
    board.asked.clear()
    from app.llm.base import ProviderError
    await talk(board, [ProviderError("down", retry=False), ranked((1, 80, []))], text, resume=False)
    assert board.asked and not leaked(contact, board.asked)


# --- only strong matches

async def test_weak_jobs_never_pad_the_list(talk):
    strong, weak = job(1, skills=("Python", "RAG"), location="Gurugram, India", **ENTRY), job(2, title="Social Media Intern (AI Content)", skills=("Canva",), location="Gurugram, India", **ENTRY)
    both = ranked((1, 90, []), (2, 95, []))
    [up, place, typed], _ = await talk(Board(strong, weak), [READ, both, sorted_as("Gurugram", True), both, sorted_as("Python", False), both], "Only in Gurugram", "Find Python jobs")
    assert [titles(r) for r in (up, place, typed)] == [[strong.title]] * 3
    assert up["content"].endswith("Only 1 strong match right now.") and place["content"] == "Only 1 strong match in Gurugram right now."
    assert typed["content"] == "Only 1 strong match for your search right now."


@pytest.mark.parametrize("score, shown", [(59, 0), (60, 1)])
async def test_sixty_is_the_lowest_score_shown(talk, monkeypatch, score, shown):
    monkeypatch.setattr("app.jobs.rank.blend", lambda *_: score)
    [up], _ = await talk(Board(job(1, **ENTRY)), [READ, ranked((1, 90, []))])
    assert len(titles(up)) == shown


async def test_five_strong_jobs_are_not_called_few(talk):
    [up], _ = await talk(Board(*(job(n, skills=("Python",), **ENTRY) for n in range(1, 7))), [READ, ranked(*((n, 90, []) for n in range(1, 7)))])
    assert len(up["jobs"]) == 5 and "Here are 5 jobs that fit, best first:" in up["content"]


async def test_no_strong_match_says_so_and_what_to_try(talk):
    far = job(1, title="React Developer", skills=("React",), location="Pune, India", **ENTRY)
    [up, typed, place], _ = await talk(Board(far), [READ, ranked((1, 30, [])), sorted_as("React", False), ranked((1, 30, [])), sorted_as("Pune", True), ranked((1, 30, []))], "Find React jobs", "Only in Pune")
    assert up["jobs"] == typed["jobs"] == place["jobs"] == []
    assert up["content"].startswith("No strong matches right now.") and typed["content"].startswith("No strong matches for React right now.")
    assert place["content"].startswith("No strong matches for React in Pune right now.")


async def test_a_few_jobs_without_a_resume(talk):
    [found], _ = await talk(Board(job(1, skills=("Python",))), [sorted_as("Python", False), ranked((1, 80, []))], "Find Python jobs", resume=False)
    assert found["content"] == "Only 1 strong match for your search right now. Upload your resume to see how well it fits you."


async def test_busy_messages_do_not_promise_a_minute(talk):
    from app.chat import NO_MATCH
    from app.llm.base import ProviderError
    [up], _ = await talk(Board(job(1)), [ProviderError("down", retry=False)])
    assert up["content"] == "My AI models are busy, so I couldn't read your resume. Please try again a little later."
    assert "Please try again a little later." in NO_MATCH and "minute" not in NO_MATCH


# --- found by the second review

ODD_CONTACTS = [
    "98765, 43210", "98765,43210", "987, 654, 3210", "98765_43210", "98765*43210", "98765 | 43210", "98765....43210", "98765\u201143210", "98765\u221243210", "98765\u200b43210", "98765\n43210",
    "+91 98765, 43210", "asha @ gmail.com", "asha@ gmail.com", "asha at gmail dot com", "asha(at)gmail.com", "asha [at] example [dot] com", "asha at gmail.com", "asha @ example.co.in",
]


@pytest.mark.parametrize("contact", ODD_CONTACTS)
async def test_oddly_typed_contact_details_are_removed_too(pool, contact):
    from app.privacy import redact
    for sentence in SENTENCES:
        assert not leaked(contact, redact(sentence.format(contact))), redact(sentence.format(contact))
    for text in (f"Python jobs {contact}", f"Find jobs, {contact}"):
        board, provider = Board(job(1, **ENTRY)), FakeProvider(ranked((1, 80, [])))
        jobs = Jobs(LLM([provider], Quota(pool, {}), retry_delay=0, round_delay=0), board, Remembers(None))
        await jobs.search(text, text, True, None, message_id=None)
        assert board.asked and not leaked(contact, board.asked) and not leaked_to_model(contact, provider)


@pytest.mark.parametrize("text", [
    "I pay ₹25,000 or ₹20,060", "Fees: 20,060, 25,000", "AI Engineer @ Booking.com since 2019, 2020, 2021", "B.Tech 2019 | 2023 | 85%", "worked at amazon.com", "CGPA 8.5, 2022, 2023, 2024",
])
def test_figures_years_and_employers_are_kept(text):
    from app.privacy import redact
    assert redact(text) == text


@pytest.mark.parametrize("text, query, want", [
    ("only in startups", "startups", REACT_PUNE), ("only in healthcare", "healthcare", REACT_PUNE), ("only in product companies", "product companies", REACT_PUNE), ("only startup jobs", "startup", REACT_PUNE),
    ("only teaching jobs", "teaching", Ask("teaching", ("Pune",))), ("just accounting roles", "accounting", Ask("accounting", ("Pune",))), ("only paid jobs", "paid", REACT_PUNE),
    ("Find me indoor sales jobs", "indoor sales", Ask("indoor sales")), ("not remote", "", Ask("React", ("Pune",), "office")), ("Find Microsoft Office jobs", "Microsoft Office", Ask("Microsoft Office")),
    ("only in Kota", "Kota", Ask("React", ("Kota",))), ("only in America", "America", Ask("React", ("United States",))),
])
def test_companies_trades_and_lookalike_words(text, query, want):
    assert understand(text, query, False, REACT_PUNE) == want


async def test_an_unknown_place_is_not_carried_into_the_next_message(talk):
    here = job(1, location="Pune, India", **ENTRY)
    [_, nowhere, again], _ = await talk(Board(here), [READ, ranked((1, 90, [])), sorted_as("Xanadu", True), sorted_as("", True), ranked((1, 90, []))], "only in Xanadu", "show me more")
    assert nowhere["jobs"] == [] and "in Xanadu" in nowhere["content"] and titles(again) == [here.title]


@pytest.mark.parametrize("answer", [
    "Placement Support adds mock interviews. The Standard plan doesn't include them.", "The fee does not include GST.", "GST is not included in that figure.", "The plan doesn't cover travel.",
])
def test_a_complete_answer_gets_no_contact_line(answer):
    from app.chat import with_contact
    assert with_contact(answer) == answer


async def test_everyday_words_do_not_hide_a_gap_during_the_upload(talk):
    RESUME.append("Plan for the next quarter. I react quickly.")
    try:
        board = Board(job(1, skills=("Python", "React", "Next.js"), **ENTRY))
        [up, later], _ = await talk(board, [READ, ranked((1, 90, ["React", "Next.js"])), sorted_as("", True), ranked((1, 90, ["React", "Next.js"]))], "jobs that fit my resume")
    finally:
        RESUME.pop()
    assert up["jobs"][0]["gap"] == later["jobs"][0]["gap"] == "React, Next.js"


async def reply_to(jobs, ask, profile):
    found = Jobs(None, Board(), Remembers(None))

    async def cards(*_):
        return [{"partial": False}] * jobs, True
    found._rank, found._board = cards, Board(job(1, location="Delhi, Pune", mode="remote", **ENTRY))
    return (await found.recommend(profile, ask)).content


@pytest.mark.parametrize("jobs, ask, resume, says", [
    (1, Ask("Python", ("Pune",), "remote"), True, "Only 1 strong remote match for your search in Pune right now."),
    (3, Ask("", ("Delhi", "Gurugram", "Noida")), True, "Only 3 strong matches in Delhi, Gurugram or Noida right now."),
    (5, Ask("", ("Pune",), "remote"), True, "Here are 5 remote jobs in Pune that fit, best first:"),
    (0, Ask("Python"), False, "No strong matches for Python right now. Try another role or skill, or browse everything at https://alumnx.com/jobs."),
    (0, Ask("", (), "remote"), True, 'No strong remote matches right now. Try without "remote", or browse everything at https://alumnx.com/jobs.'),
    (0, Ask("", ("Pune",)), True, "No strong matches in Pune right now. Try another place, or browse everything at https://alumnx.com/jobs."),
    (0, Ask("React"), True, "No strong matches for React right now. I only show jobs that fit your resume well. Try another role or skill, ask for jobs that fit your resume, or browse everything at https://alumnx.com/jobs."),
    (0, Ask(), True, 'No strong matches right now. Try asking for a skill or role, such as "Python jobs", or browse everything at https://alumnx.com/jobs.'),
])
async def test_every_reply_reads_well(jobs, ask, resume, says):
    assert await reply_to(jobs, ask, READ if resume else None) == says


# --- partial matches, only when fewer than three jobs are strong

FITS = {"skills": ("Python", "RAG"), **ENTRY}
HALF = {"skills": ("Python", "RAG", "Kafka", "Scala", "Go"), **ENTRY}  # two of five: 12 points of 30


def split(reply):
    return [j["title"] for j in reply["jobs"] if not j["partial"]], [(j["title"], j["score"], j["gap"]) for j in reply["jobs"] if j["partial"]]


async def test_a_short_list_also_offers_up_to_two_partial_matches(talk):
    board = Board(job(1, **FITS), *(job(n, **HALF) for n in (2, 3, 4)))
    [up], _ = await talk(board, [READ, ranked((2, 60, ["Kafka"]), (1, 90, []), (3, 65, []), (4, 55, ["Scala"]))])
    strong, partial = split(up)
    assert strong == ["AI Engineer 1"] and up["jobs"][0]["partial"] is False  # strong ones first
    assert partial == [("AI Engineer 3", 58, "Kafka, Scala"), ("AI Engineer 2", 54, "Kafka, Scala")]  # the gap is filled in when the model left it out
    assert up["content"].endswith("Only 1 strong match right now.")


async def test_three_strong_matches_need_no_partial_ones(talk):
    [up], _ = await talk(Board(*(job(n, **FITS) for n in (1, 2, 3)), job(4, **HALF)), [READ, ranked(*((n, 90, []) for n in (1, 2, 3)), (4, 60, []))])
    assert split(up) == (["AI Engineer 1", "AI Engineer 2", "AI Engineer 3"], [])


@pytest.mark.parametrize("total, shown", [(44, 0), (45, 1), (59, 1)])
async def test_partial_means_45_to_59(talk, monkeypatch, total, shown):
    monkeypatch.setattr("app.jobs.rank.blend", lambda *_: total)
    [up], _ = await talk(Board(job(1, **HALF)), [READ, ranked((1, 60, []))])
    assert len(split(up)[1]) == shown and split(up)[0] == []


@pytest.mark.parametrize("title, skills", [
    ("Social Media Intern (AI Content)", ()), ("Social Media Intern (AI Content)", ("Python", "Canva", "Copywriting")), ("Product Designer", ()), ("Sales Executive", ("Python", "Cold Calling")),
])
async def test_an_unrelated_role_is_never_a_partial_match(talk, monkeypatch, title, skills):
    monkeypatch.setattr("app.jobs.rank.blend", lambda *_: 55)
    [up], _ = await talk(Board(job(1, title=title, skills=skills, **ENTRY)), [READ, ranked((1, 60, []))])
    assert up["jobs"] == []


async def test_the_same_role_with_no_skills_listed_says_so(talk):
    [up], _ = await talk(Board(job(1, title="AI Engineer – FDE", skills=(), **ENTRY)), [READ, ranked((1, 90, []))])
    [card] = up["jobs"]
    assert card["partial"] and card["score"] == 50 and card["why"] == "It is an AI Engineer role, but the listing names no skills, so check its details."


async def test_only_partial_matches_are_announced(talk):
    [up, place], _ = await talk(Board(job(1, location="Pune, India", **HALF)), [READ, ranked((1, 60, [])), sorted_as("Pune", True), ranked((1, 60, []))], "Only in Pune")
    assert up["content"].endswith("No strong matches right now, but there is 1 partial match below.")
    assert place["content"] == "No strong matches in Pune right now, but there is 1 partial match below."


async def test_no_partial_matches_without_a_resume(talk):
    [found], _ = await talk(Board(job(1, **HALF)), [sorted_as("Python", False), ranked((1, 50, []))], "Find Python jobs", resume=False)
    assert found["jobs"] == []


@pytest.mark.parametrize("title, other", [
    ("Social Media Intern (AI Content)", True), ("Sales Executive - AI Products", True), ("UI/UX Designer", True), ("HR Recruiter (AI Hiring)", True), ("Content Writer, AI", True), ("Digital Marketing Trainee", True),
    ("AI Engineer – Marketing", False), ("Sales Engineer", False), ("Machine Learning Engineer", False), ("System Design Trainee", False), ("Trainee - AI (Freshers)", False),
])
async def test_another_line_of_work_is_never_shown_however_high_it_scores(talk, title, other):
    [up], _ = await talk(Board(job(1, title=title, **FITS)), [READ, ranked((1, 95, []))])
    assert len(up["jobs"]) == (0 if other else 1)


async def test_another_line_of_work_is_shown_when_asked_for(talk):
    [_, found], _ = await talk(Board(job(1, title="UI/UX Designer", **FITS)), [READ, sorted_as("UI/UX Designer", True), ranked((1, 95, []))], "Find UI/UX designer jobs")
    assert len(found["jobs"]) == 1


def test_another_line_of_work_depends_on_the_resume():
    marketer = Profile(skills=["Digital Marketing", "Canva"], years_experience=1, roles=["Marketing Executive"], qualifications=[], summary="")
    posting = Job(id="1", title="Digital Marketing Trainee", company="", location="", mode="", experience="", skills=(), url="")
    assert not other_field(posting, marketer)
    assert other_field(posting, marketer.model_copy(update={"skills": ["Python"], "roles": ["AI Engineer"]}))


# --- the checks after ranking took 2 seconds on the live server

def test_a_skill_name_is_worked_out_once():
    words._short.cache_clear()
    for _ in range(50):
        has_skill("Python, RAG", "LLM APIs")
    assert words._short.cache_info().misses < 400 < words._short.cache_info().hits


def test_a_long_text_is_worked_out_once_and_never_kept(monkeypatch):
    done, work = [], words._plain
    monkeypatch.setattr(words, "_plain", lambda text: done.append(text) or work(text))
    resume = words.Text("TESTPERSON built RAG assistants with Python. " * 20)
    assert words.shown_in(resume, "Python") and words.shown_in(resume, "RAG") and not words.shown_in(resume, "Kafka")
    assert sum(len(t) > 80 for t in done) == 1
    words._short.cache_clear()
    words.plain("TESTPERSON " * 20)
    assert words._short.cache_info().currsize == 0  # the file is dropped once read, so no copy may stay in the cache
