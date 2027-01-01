import json
from uuid import uuid4

import pytest

from app import evals

from app.chat import CONTACT, JOIN, Reply
from app.evals import ROOT, fingerprint, gate, load_questions, score, sync_runs
from app.kb import load_sections

FEE = {
    "id": "fee", "type": "answerable", "question": "Cost?", "history": [], "must_include": ["25,000", ["GST", "tax"]],
    "must_not_include": ["free"], "sections": ["S3", "S3.1"],
}
REFUND = FEE | {"type": "unanswerable", "must_include": [], "must_not_include": ["no refund"], "sections": []}


def reply(content, sources=("S3",), kind="answer", answered_by="model", quotes=None):
    return Reply(kind=kind, content=content, sources=[{"id": s, "title": "x", "quotes": [content] if quotes is None else quotes} for s in sources], trace={"answered_by": answered_by})


@pytest.mark.parametrize("question, given, outcome", [
    (FEE, reply("It costs ₹25,000 incl. GST."), "passed"),
    (FEE, reply("It costs ₹25,000 including tax."), "passed"),
    (FEE, reply("It costs ₹1,25,000 incl. GST."), "wrong"),  # the figure must match whole
    (FEE, reply("It costs ₹25,000."), "wrong"),
    (FEE, reply("₹25,000 incl. GST", ["S6"]), "wrong"),
    (FEE | {"must_include": ["18 Jan"]}, reply("It starts on 18 January 2027."), "passed"),
    (FEE | {"must_include": ["18 Jan"]}, reply("It starts on 18 June 2027."), "wrong"),
    (FEE | {"must_include": ["11 AM to 1 PM"]}, reply("From 11:00 AM to 1:00 PM IST"), "passed"),
    (FEE, reply("₹25,000 incl. GST, or free"), "unsupported"),
    (FEE, reply("₹25,000 incl. GST", quotes=["₹20,060 incl. GST"]), "unsupported"),  # a price nobody can check
    (FEE | {"must_be_quoted": ["18 Jan"]}, reply("₹25,000 incl. GST", quotes=["₹25,000"]), "wrong"),
    (FEE | {"contact": False}, reply(f"₹25,000 incl. GST\n\n{CONTACT}"), "wrong"),
    (FEE | {"next_step": True}, reply("₹25,000 incl. GST"), "wrong"),
    (FEE | {"next_step": True, "contact": False}, reply(f"₹25,000 incl. GST\n\n{JOIN}"), "passed"),
    (FEE, reply("Not in the knowledge base", [], "refusal"), "refused"),
    (FEE, reply("₹25,000 GST", answered_by="closest_section"), "no_reply"),
    (REFUND, reply("Not in the knowledge base", [], "refusal"), "passed"),
    (REFUND, reply("Refunds are not covered. The fee is ₹25,000."), "passed"),
    (REFUND, reply("You get your money back within a week."), "unsupported"),
    (REFUND, reply("There is no refund. Other terms are not covered."), "unsupported"),
])
def test_scoring(question, given, outcome):
    found, problem = score(question, given)
    assert found == outcome
    assert bool(problem) == (outcome != "passed")


def test_there_are_37_questions_and_their_sections_exist():
    questions, sections = load_questions(), load_sections()
    assert len(questions) == len({q["id"] for q in questions}) == 37
    assert [sum(q["type"] == t for q in questions) for t in ("answerable", "unanswerable", "tricky")] == [27, 7, 3]
    assert all(s in sections for q in questions for s in q["sections"])


def run(**changes):
    return {
        "id": str(uuid4()), "kind": "kb", "model": "m", "created_at": "2026-12-30T10:00:00+00:00", "fingerprint": fingerprint(),
        "total": 37, "passed": 36, "unsupported": 0, "results": [],
    } | changes


def test_the_gate_wants_a_good_score_for_exactly_this_code():
    assert gate([run()]) is None
    assert "35" in gate([run(passed=34)])
    assert "unsupported" in gate([run(unsupported=1)])
    assert "changed" in gate([run(fingerprint="old")])
    assert "run" in gate([])
    old_failure, new_pass = run(passed=3), run(created_at="2026-12-30T11:00:00+00:00")
    assert gate([new_pass, old_failure]) is None


def test_the_fingerprint_ignores_line_endings_but_not_content(tmp_path):
    a, b, c = (tmp_path / n for n in "abc")
    a.write_bytes(b"x\r\ny"), b.write_bytes(b"x\ny"), c.write_bytes(b"x\nz")
    assert fingerprint([a]) == fingerprint([b]) != fingerprint([c])


async def test_saved_runs_are_loaded_into_the_database_once(pool, tmp_path):
    (tmp_path / "kb-1.json").write_text(json.dumps(run()), encoding="utf-8")
    await sync_runs(pool, tmp_path)
    await sync_runs(pool, tmp_path)
    [row] = await pool.fetch("select * from eval_runs where results ->> 'fingerprint' = $1 and model = 'm'", fingerprint())
    assert (row["kind"], row["total"], row["passed"], row["created_at"].isoformat()) == ("kb", 37, 36, "2026-12-30T10:00:00+00:00")


def test_the_held_out_set_is_separate_and_never_opens_the_gate():
    held_out, sections = load_questions(ROOT / "evals" / "kb_questions_held_out.json"), load_sections()
    dev = load_questions()
    assert len(held_out) == len({q["id"] for q in held_out}) == 15
    assert sum(q["type"] == "unanswerable" and "trap" not in q for q in held_out) == 4
    assert not {q["id"] for q in held_out} & {q["id"] for q in dev} and not {q["question"] for q in held_out} & {q["question"] for q in dev}
    assert all(s in sections for q in held_out for s in q["sections"])
    assert gate([run(passed=20), run(kind="kb_held_out", passed=15, total=15, created_at="2026-12-31T10:00:00+00:00")])
    assert gate([run(), run(kind="kb_held_out", passed=0, total=15, created_at="2026-12-31T10:00:00+00:00")]) is None


JOB_CASE = {
    "resume": "Python and SQL, 3 years", "profile": {"years_experience": 3}, "must_be_in_top_3": ["a"], "must_not_be_shown": ["z"],
    "jobs": [{"id": i, "title": f"Job {i}", "skills": ["Python", "Kafka"]} for i in "abcdz"],
}


def cards(ids, **more):
    return [{"url": f"https://alumnx.com/jobs/{i}", "title": f"Job {i}", "score": 80, "matched_skills": ["Python"], "gap": "", "why": "Your Python fits."} | more for i in ids]


@pytest.mark.parametrize("shown, years, outcome", [
    (cards("bca"), 3, "passed"), (cards("bcda"), 3, "wrong"), (cards("az"), 3, "wrong"), ([], 3, "no_reply"), (cards("a"), 6, "wrong"),
    (cards("a", why="Your Kafka fits."), 3, "unsupported"), (cards("a", matched_skills=["Kafka"]), 3, "unsupported"), (cards("a", score=None), 3, "no_reply"),
])
def test_job_matches_are_scored(shown, years, outcome):
    assert evals.score_jobs(JOB_CASE, shown, {"skills": ["Python"], "years_experience": years})[0] == outcome


def test_an_invented_profile_skill_fails():
    assert evals.score_jobs(JOB_CASE, cards("a"), {"skills": ["Rust"], "years_experience": 3})[0] == "unsupported"


def test_the_job_gate_needs_every_case_and_this_exact_code():
    run = {"kind": "jobs", "created_at": "2027-01-01T00:00:00+00:00", "fingerprint": evals.fingerprint(evals.job_files()), "passed": 4, "total": 4}
    assert evals.jobs_gate([run]) is None
    assert "3 of 4" in evals.jobs_gate([run | {"passed": 3}])
    assert "changed" in evals.jobs_gate([run | {"fingerprint": "old"}])
    assert evals.jobs_gate([])


FRESHER = {"resume": "Python, FAISS and agent evaluation. MCP tools.", "profile": {"years_experience": 0}}


@pytest.mark.parametrize("change, outcome", [
    ({}, "passed"), ({"gap": "MCP"}, "wrong"), ({"gap": "Kafka, Vector Databases"}, "wrong"), ({"title": "Head of AI"}, "wrong"), ({"location": "Pune, India"}, "wrong"),
    ({"score": None}, "wrong"), ({"matched_skills": [], "score": 90}, "wrong"),
])
def test_a_follow_up_is_scored(change, outcome):
    card = {"title": "AI Engineer", "url": "x/a", "location": "Gurugram, India", "score": 80, "relevant": False, "matched_skills": ["Python"], "gap": "Kafka"} | change
    step = {"text": "Only in Gurugram", "place": "Gurugram", "must_be_shown": ["a"]}
    assert evals.score_step(FRESHER, step, [card])[0] == outcome
    assert evals.score_step(FRESHER, step, [])[0] == "no_reply"


def test_a_score_without_a_resume_fails():
    card = {"title": "AI Engineer", "url": "x/a", "location": "", "score": None, "relevant": True, "matched_skills": [], "gap": ""}
    case = {"resume": "", "profile": None}
    assert evals.score_step(case, {"text": "x"}, [card])[0] == "passed"
    assert evals.score_step(case, {"text": "x"}, [card | {"score": 100}])[0] == "wrong"


def test_a_hand_written_skill_is_never_a_gap():
    case = FRESHER | {"never_a_gap": ["Agent orchestration"]}
    assert evals.gap_in_resume(case, {"title": "x", "gap": "Agent Orchestration"}) and not evals.gap_in_resume(case, {"title": "x", "gap": "Kafka"})


def test_weak_or_padded_lists_fail():
    case = FRESHER | {"must_not_be_shown": ["bad"]}
    card = {"title": "x", "score": 80, "url": "https://alumnx.com/jobs/ok"}
    assert evals.padding(case, [card], "Only 1 strong match right now.") == "" == evals.padding(case, [card] * 5, "Here are 5 jobs")
    assert "59" in evals.padding(case, [card | {"score": 59}], "Only 1 strong match right now.")
    assert "should not" in evals.padding(case, [card | {"url": "https://alumnx.com/jobs/bad"}], "Only 1 strong match right now.")
    assert "only 1" in evals.padding(case, [card], "Here is the job that fits best:")


def test_our_contact_line_does_not_count_as_admitting_a_gap():
    from app.chat import CONTACT
    assert score(REFUND, reply(f"Yes, you get it all back.\n\n{CONTACT}"))[0] == "unsupported"


def test_the_reversed_plan_answer_fails():
    question = next(q for q in load_questions() if q["id"] == "plan-which-one")
    assert score(question, reply("The Standard plan has mock interviews. Placement Support does not.", ["S3.1"]))[0] != "passed"
    assert score(question, reply("The plan with Placement Support has mock interviews. The Standard plan does not include them.", ["S3.3"]))[0] == "passed"


def test_partial_matches_are_checked_too():
    case = FRESHER | {"must_not_be_shown": ["bad"], "must_be_partial": ["half"]}
    strong = {"title": "s", "score": 80, "partial": False, "gap": "", "url": "https://alumnx.com/jobs/s"}
    half = strong | {"title": "h", "score": 50, "partial": True, "url": "https://alumnx.com/jobs/half"}
    says = "Only 1 strong match right now."
    assert evals.padding(case, [strong, half], says) == ""
    assert "not offered" in evals.padding(case, [strong], says)
    assert "44" in evals.padding(case, [strong, half | {"score": 44}], says)
    assert "60" in evals.padding(case, [strong, half | {"score": 60}], says)
    assert "more than 2" in evals.padding(case, [strong, half, half, half], says)
    assert "after" in evals.padding(case, [half, strong], says)
    assert "3 strong" in evals.padding(case, [strong] * 3 + [half], "Only 3 strong matches right now.")
    assert "should not" in evals.padding(case, [strong, half | {"url": "https://alumnx.com/jobs/bad"}], says)
