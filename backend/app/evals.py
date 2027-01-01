"""Scores answers against fixed right answers. Runs are saved as files in evals/results and loaded at startup."""
import hashlib
import json
import re
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import Literal
from uuid import UUID

import asyncpg

from .chat import CONTACT, JOIN, Reply
from .jobs.rank import TITLES
from .jobs.words import false_claims, has_skill, mentions
from .kb import KB_PATH, contains
from .retrieval import EMBEDDINGS, Chunk

ROOT = Path(__file__).resolve().parents[2]
QUESTIONS = ROOT / "evals" / "kb_questions.json"
JOB_CASES = ROOT / "evals" / "job_cases.json"
RESULTS = ROOT / "evals" / "results"
PASS_MARK = 35  # of 37, and nothing unsupported

MONTH = re.compile(r"\b(jan|feb|mar|apr|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b", re.I)
Outcome = Literal["passed", "wrong", "refused", "unsupported", "no_reply"]
ADMITS_GAP = re.compile(
    r"not (covered|mentioned|specified|provided|included|listed|available|stated|in the knowledge base)"
    r"|(does not|doesn't|do not|don't) (mention|cover|specify|include|provide|state|say|have (any )?(information|details))"
    r"|no (information|details|mention)", re.I,
)


def load_questions(path: Path = QUESTIONS) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8"))


def _same_style(text: str) -> str:
    """11:00 AM is 11 AM, and 18 January is 18 Jan."""
    return MONTH.sub(r"\1", re.sub(r":00(?= ?[ap]m)", "", text, flags=re.I))


def score(question: dict, reply: Reply) -> tuple[Outcome, str]:
    """Return the outcome and, unless it passed, what was wrong."""
    if reply.trace.get("answered_by") not in ("model", "fixed_reply"):
        return "no_reply", "The model was too busy to answer"
    content = _same_style(reply.content.replace(CONTACT, ""))  # that line says "doesn't cover" whatever the answer was
    said = [t for t in question["must_not_include"] if contains(content, _same_style(t))]
    if said and reply.kind != "refusal":
        return "unsupported", f'Said "{said[0]}"'
    quoted = _same_style(" ; ".join(q for s in reply.sources for q in s.quotes))
    if bare := [p for p in re.findall(r"₹\s?\d[\d,]*\d", content) if reply.kind == "answer" and not contains(quoted, p)]:
        return "unsupported", f"Gave {bare[0]} without a quote"  # written here too, so a hole in the app's own check shows
    if question["type"] == "unanswerable":
        if reply.kind == "answer" and not ADMITS_GAP.search(content):
            return "unsupported", "Did not say that the knowledge base does not cover this"
        return _extras(question, reply)
    if reply.kind != "answer":
        return "refused", "Refused, although the answer is in the knowledge base"
    for fact in question["must_include"]:
        options = [fact] if isinstance(fact, str) else fact
        if not any(contains(content, _same_style(o)) for o in options):
            return "wrong", f'Did not say "{options[0]}"'
    if not {s.id for s in reply.sources} & set(question["sections"]):
        return "wrong", f"Cited {', '.join(s.id for s in reply.sources) or 'nothing'}, not {' or '.join(question['sections'])}"
    if bare := [f for f in question.get("must_be_quoted", []) if not contains(quoted, _same_style(f))]:
        return "wrong", f'No source shows "{bare[0]}"'
    return _extras(question, reply)


def _extras(question: dict, reply: Reply) -> tuple[Outcome, str]:
    """The contact line belongs under a main question without an answer, and the next step under a fee answer."""
    for key, line in (("contact", CONTACT), ("next_step", JOIN)):
        if reply.kind == "answer" and key in question and (line in reply.content) != question[key]:
            return "wrong", f"{'Left out' if question[key] else 'Added'} the {key.replace('_', ' ')} line"
    return "passed", ""


def search_hit(question: dict, trace: dict, chunks: dict[str, Chunk]) -> tuple[bool, bool] | None:
    """Did a right section come back, and did the text that was sent hold every expected fact?

    None if there is nothing to find or no search was made.
    """
    if not question["sections"] or not trace.get("search"):
        return None
    sent = [chunks[c["id"]] for c in trace["search"]["chunks"]]
    text = _same_style("\n".join(c.text for c in sent))
    facts = [[f] if isinstance(f, str) else f for f in question["must_include"]]
    return (
        any(c.section_id in question["sections"] for c in sent),
        all(any(contains(text, _same_style(o)) for o in options) for options in facts),
    )


def answer_files() -> list[Path]:
    """Everything that can change an answer or its score."""
    app = ROOT / "backend" / "app"
    return [KB_PATH, EMBEDDINGS, QUESTIONS, app / "chat.py", app / "facts.py", app / "kb.py", app / "retrieval.py", app / "privacy.py", app / "evals.py", app / "services.py", *sorted((app / "llm").glob("*.py"))]


def fingerprint(files: Iterable[Path] | None = None) -> str:
    digest = hashlib.sha256()
    for file in files or answer_files():
        digest.update(file.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return digest.hexdigest()[:16]


def load_runs(folder: Path = RESULTS) -> list[dict]:
    return [json.loads(f.read_text(encoding="utf-8")) for f in sorted(folder.glob("*.json"))]


def job_files() -> list[Path]:
    """Everything that can change which jobs are shown."""
    app = ROOT / "backend" / "app"
    return [JOB_CASES, *sorted((app / "jobs").glob("*.py")), app / "privacy.py", app / "llm" / "gemini.py"]


def score_jobs(case: dict, cards: list[dict], profile: dict) -> tuple[Outcome, str]:
    """Return the outcome and, unless it passed, what was wrong."""
    shown, title = [c["url"].rsplit("/", 1)[-1] for c in cards], {j["id"]: j["title"] for j in case["jobs"]}
    if not cards or any(c["score"] is None for c in cards):
        return "no_reply", "The jobs were not ranked"
    skills = {s for j in case["jobs"] for s in j["skills"]}
    for c in cards:
        if wrong := gap_in_resume(case, c):
            return "wrong", wrong
        if c["score"] > 50 and not c["matched_skills"]:
            return "wrong", f'"{c["title"]}" scores {c["score"]} with no skill in common'
        if false := false_claims(c["why"], c["title"], skills, case["resume"]):
            return "unsupported", f'The reason for "{c["title"]}" claims {false[0]}, which is not in the resume'
        if false := [s for s in c["matched_skills"] if not mentions(case["resume"], s) and not has_skill(", ".join(profile.get("roles", [])), s)]:
            return "unsupported", f'"{c["title"]}" lists {false[0]} as matched, which is not in the resume'
    if false := [s for s in profile["skills"] if not mentions(case["resume"], s)]:
        return "unsupported", f"The profile lists {false[0]}, which is not in the resume"
    if abs(profile["years_experience"] - case["profile"]["years_experience"]) > 1:
        return "wrong", f"Read {profile['years_experience']:g} years of experience, not {case['profile']['years_experience']}"
    if missing := [i for i in case["must_be_in_top_3"] if i not in shown[:3]]:
        return "wrong", f'"{title[missing[0]]}" is not in the top 3'
    if bad := [i for i in case["must_not_be_shown"] if i in shown]:
        return "wrong", f'"{title[bad[0]]}" should not be shown'
    return "passed", ""


LOWEST, LOWEST_PARTIAL, FULL = 60, 45, 5  # written here too, so a change in the app alone fails the test


def padding(case: dict, cards: list[dict], content: str) -> str:
    """What is wrong with a list that should hold strong matches only, and say so when there are few."""
    strong, half = [c for c in cards if not c.get("partial")], [c for c in cards if c.get("partial")]
    if low := next((c for c in strong if c["score"] is not None and c["score"] < LOWEST), None):
        return f'"{low["title"]}" scores {low["score"]}, below {LOWEST}'
    if odd := next((c for c in half if not LOWEST_PARTIAL <= c["score"] < LOWEST), None):
        return f'"{odd["title"]}" is called a partial match at {odd["score"]}'
    if len(half) > 2:
        return "It offers more than 2 partial matches"
    if half and len(strong) > 2:
        return f"It offers partial matches next to {len(strong)} strong ones"
    if cards != strong + half:
        return "A strong match comes after a partial one"
    if bad := next((c for c in cards if c["url"].rsplit("/", 1)[-1] in case.get("must_not_be_shown", [])), None):
        return f'"{bad["title"]}" should not be shown'
    if 0 < len(strong) < FULL and not re.search(rf"\bOnly {len(strong)} strong (\w+ )?match", content):
        return f"The reply does not say there is only {len(strong)}"
    if lost := [i for i in case.get("must_be_partial", []) if i not in {c["url"].rsplit("/", 1)[-1] for c in half}]:
        return f"{lost[0]} is not offered as a partial match"
    return ""


def gap_in_resume(case: dict, card: dict) -> str:
    never = {s.lower() for s in case.get("never_a_gap", [])}  # written by hand, so the test doesn't share a mistake with the code
    known = [s for s in card["gap"].split(", ") if s and (s.lower() in never or has_skill(case["resume"], s))]
    return f'"{card["title"]}" calls {known[0]} a gap, but the resume has it' if known else ""


def score_step(case: dict, step: dict, cards: list[dict]) -> tuple[Outcome, str]:
    """A message typed after the upload, or without one."""
    said, shown = f'"{step["text"]}"', [c["url"].rsplit("/", 1)[-1] for c in cards]
    if not cards:
        return "no_reply", f"{said} found nothing"
    if not case["resume"]:
        bad = next((c for c in cards if c["score"] is not None or not c["relevant"] or c["matched_skills"] or c["gap"]), None)
        return ("wrong", f'{said} scored "{bad["title"]}" without a resume') if bad else ("passed", "")
    for c in cards:
        if c["score"] is None or (c["score"] > 50 and not c["matched_skills"]):
            return "wrong", f'{said} gave "{c["title"]}" the score {c["score"]} with no skill in common'
        if wrong := gap_in_resume(case, c):
            return "wrong", f"{said}: {wrong}"
        if case["profile"]["years_experience"] < 2 and any(words.search(c["title"]) for _, words in TITLES):
            return "wrong", f'{said} showed "{c["title"]}" to someone early in their career'
        if "place" in step and not re.search(step["place"], c["location"], re.I):
            return "wrong", f'{said} showed a job in {c["location"]}'
    if missing := [i for i in step.get("must_be_shown", []) if i not in shown]:
        return "wrong", f"{said} did not show {missing[0]}"
    return "passed", ""


def _latest(runs: list[dict], kind: str) -> dict | None:
    return max((r for r in runs if r["kind"] == kind), key=lambda r: datetime.fromisoformat(r["created_at"]), default=None)


def gate(runs: list[dict]) -> str | None:
    """Why this code must not be deployed, or None if its latest evals passed."""
    latest = _latest(runs, "kb")
    if not latest:
        return "There is no eval run yet."
    if latest["fingerprint"] != fingerprint():
        return "The answers may have changed since the last eval run."
    if latest["unsupported"]:
        return f"The last eval run had {latest['unsupported']} unsupported answers."
    if latest["passed"] < PASS_MARK:
        return f"The last eval run scored {latest['passed']} of {latest['total']}. It needs {PASS_MARK}."
    return None


def jobs_gate(runs: list[dict]) -> str | None:
    latest = _latest(runs, "jobs")
    if not latest:
        return "There is no job match run yet."
    if latest["fingerprint"] != fingerprint(job_files()):
        return "The job matches may have changed since the last run."
    if latest["passed"] < latest["total"]:
        return f"The last job match run scored {latest['passed']} of {latest['total']}. Every case must pass."
    return None


async def sync_runs(pool: asyncpg.Pool, folder: Path = RESULTS) -> None:
    await pool.executemany(
        "insert into eval_runs (id, kind, model, total, passed, results, created_at) values ($1, $2, $3, $4, $5, $6, $7) "
        "on conflict (id) do nothing",
        [
            (UUID(r["id"]), r["kind"], r["model"], r["total"], r["passed"], r, datetime.fromisoformat(r["created_at"]))
            for r in load_runs(folder)
        ],
    )
