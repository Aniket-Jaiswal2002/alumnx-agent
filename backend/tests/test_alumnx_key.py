"""The organiser's key does all the work, and logs what it is sent. Contact details must never reach any key, and it must stop before its budget ends."""
import json
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app import services
from app.chat import Chat, Classification, KBAnswer
from app.kb import load_sections
from app.llm.base import Usage
from app.llm.budget import Budget
from app.privacy import clean
from app.retrieval import DIMENSIONS, Retriever
from conftest import FakeProvider

RESUME = "TEST PERSON\ntest.person@example.com | +91 98765 43210 | https://example.com/me\nAddress: Flat 12, Sample Towers, Pune 411001\nBackend engineer, 6 years. Skills: Java, Spring Boot, Kafka.\n" + "Built payment services at a bank in Pune. " * 20
KB = {"route": "kb", "category": "programs_fees", "search_query": "accelerator fee", "use_resume": False}
ANSWER = {
    "answerable": True, "answer": "₹25,000.", "quotes": [{"text": "With Placement Support (₹25,000 incl. GST)", "section_id": "S3.1"}], "main_question_answered": True,
}


class Google(HTTPServer):
    """Answers like Gemini. Everything it is sent is kept in seen."""

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.seen, self.status, self.error, self.usage = [], 200, "no", {"budget_usd": 0.55, "spent_usd": 0.0}
        self.url = f"http://127.0.0.1:{self.server_port}"
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def generated(self):
        return [body for path, body in self.seen if "generateContent" in path]


class Handler(BaseHTTPRequestHandler):
    def _send(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._send(200 if self.server.usage else 500, self.server.usage or {})

    def do_POST(self):
        body = self.rfile.read(int(self.headers["content-length"])).decode()
        self.server.seen.append((self.path, body))
        if self.server.status != 200:
            return self._send(self.server.status, {"error": {"message": self.server.error, "code": self.server.status, "status": "X"}})
        if "mbed" in self.path:
            values = [1.0] + [0.0] * (DIMENSIONS - 1)
            return self._send(200, {"embeddings": [{"values": values}], "embedding": {"values": values}})
        said = KB if "search_query" in body else ANSWER
        self._send(200, {
            "candidates": [{"content": {"role": "model", "parts": [{"text": json.dumps(said)}]}, "finishReason": "STOP"}],
            "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 10, "thoughtsTokenCount": 5},
        })

    def log_message(self, *a):
        pass


@pytest.fixture
def alumnx(monkeypatch):
    server = Google()
    monkeypatch.setattr(services, "ALUMNX_URL", server.url)
    yield server
    server.shutdown()


@pytest.fixture
def llm(pool, settings, alumnx):
    llm = services.build_llm(settings.model_copy(update={"gemini_fde_talent_hunt_key": "shared"}), pool)
    groq = FakeProvider(name="groq", model="openai/gpt-oss-120b")
    llm.providers.append(groq)
    llm._retry_delay = 0
    return llm


def backup_answers(llm):
    llm.providers[1].queue += [Classification(**KB), KBAnswer(**ANSWER)]


def chat(llm, pool):
    return Chat(llm, load_sections(), Retriever(pool, llm))


async def test_the_alumnx_key_does_every_step(llm, pool, alumnx):
    reply = await chat(llm, pool).reply("What does the placement plan cost?", [])
    assert reply.kind == "answer" and len(alumnx.seen) == 3
    for stage in ("resume_extract", "rerank", "sentiment"):
        await llm.complete(stage, [{"role": "user", "content": "short"}], Classification)
    assert len(alumnx.seen) == 6 and llm.providers[1].calls == []
    assert {r["provider"] for r in await pool.fetch("select provider from llm_calls")} == {"alumnx"}


SECRETS = ("test.person", "98765", "example.com", "Flat 12", "411001")


async def test_contact_details_are_stripped_from_everything_sent_to_any_key(llm, alumnx):
    history = [{"role": "user", "content": RESUME}, {"role": "assistant", "content": "I noted test.person@example.com."}, {"role": "user", "content": RESUME}]
    for stage in ("classify", "answer", "resume_extract", "rerank"):
        await llm.complete(stage, history, Classification)
    await llm.embed(RESUME)
    alumnx.status = 500
    llm.providers[1].queue.append(Classification(**KB))
    await llm.complete("resume_extract", history, Classification)
    sent = json.dumps(alumnx.seen) + json.dumps(llm.providers[1].calls, default=str)
    assert sent.count("Kafka") > 5 and not [x for x in SECRETS if x in sent]


@pytest.mark.parametrize("line, kept", [
    ("Address: 14 Sample Street, Pune", ""), ("Permanent Address - H.No 4-5/6, Sampleguda, Warangal", ""), ("Flat No. 302, Sample Residency, Hyderabad - 500081", ""),
    ("12-3 Sample Nagar, Hyderabad", ""), ("221B Sample Road, Bengaluru, Karnataka 560001", ""), ("Pune, Maharashtra - 411 001, India", ""), ("PIN: 411001", ""),
    ("Asha | 14 Sample Colony, Pune | AI Engineer", "AI Engineer"), ("asha at (408) 555-2019", "asha"), ("call 98765 \u2013 43210 or 98765/43210", "call"),
    ("see https://asha.example.com/cv and www.asha.example.com", "see"), ("github.com/asha linkedin.com/in/asha", ""),
])
def test_contact_details_and_addresses_are_removed(line, kept):
    [out] = clean([{"role": "user", "content": line}])
    assert not any(x in out["content"] for x in ("Sample", "Warangal", "4110", "411 0", "5000", "5600", "98765", "43210", "555", "example", "/asha")) and kept in out["content"]


@pytest.mark.parametrize("text", [
    "Grew the service to 250000 users in 12 months", "Built 3 block storage tools and 12 road maps for 5 main products", "Address book app with React, 2019 - 2022", "Shipped 12 Data Layout tools",
    "Is support@alumnx.com or +91 99490 14298 the right contact?", "Is https://alumnx.com/jobs the job board?", "What is the address of the Hyderabad office?",
    "Does it run 18 Jan to 26 Feb 2027, 9 to 10 PM?", "Is linkedin.com/in/vijenderp the founder?", "Python, FastAPI, Node.js, ASP.NET, C++, 01/2021 - 12/2024",
])
def test_ordinary_text_is_left_alone(text):
    assert clean([{"role": "user", "content": text}])[0]["content"] == text


def test_no_eval_question_or_made_up_resume_loses_a_word():
    from app.evals import JOB_CASES, load_questions
    texts = [q["question"] for q in load_questions()] + [c["resume"] for c in json.loads(JOB_CASES.read_text(encoding="utf-8"))]
    assert [t for t in texts if clean([{"role": "user", "content": t}])[0]["content"] != t] == []


async def test_the_order_is_alumnx_then_groq_and_never_another_gemini_key(settings, pool, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "mine")
    llm = services.build_llm(settings.model_copy(update={"gemini_fde_talent_hunt_key": "a", "groq_api_key": "c"}), pool)
    assert [(p.name, p.model_for("answer")) for p in llm.providers] == [("alumnx", "gemini-3.1-flash-lite"), ("groq", "openai/gpt-oss-120b")]
    assert [e.name for e in llm.embedders] == ["alumnx"] and not hasattr(settings, "gemini_api_key")
    keys = settings.model_copy(update={"gemini_fde_talent_hunt_key": "a", "groq_api_key": "c"})
    assert [p.name for p in services.build_llm(keys, pool, fallback=False).providers] == ["alumnx"]


@pytest.mark.parametrize("status, error, reason", [
    (502, "Upstream error", "overloaded"), (429, "Monthly budget used up", "budget"), (401, "Wrong key", "error"),
])
async def test_when_the_alumnx_key_fails_groq_answers_and_the_trace_says_so(llm, pool, alumnx, status, error, reason):
    alumnx.status, alumnx.error = status, error
    backup_answers(llm)
    reply = await chat(llm, pool).reply("What does the placement plan cost?", [])
    assert reply.kind == "answer" and reply.trace["search"]["by"] == "keywords only"
    events = await pool.fetch("select stage, from_provider, to_provider, reason from provider_events order by created_at")
    assert [tuple(e) for e in events][0] == ("classify", "alumnx", "groq", reason)
    assert {e["stage"] for e in events} == {"classify", "embed", "answer"}


async def test_a_timeout_on_one_key_does_not_pause_the_other(llm, alumnx):
    llm._paused_until[("alumnx", "gemini-3.1-flash-lite")] = float("inf")
    backup_answers(llm)
    await llm.complete("classify", [{"role": "user", "content": "hi"}], Classification)
    assert alumnx.seen == [] and len(llm.providers[1].calls) == 1


async def spend(pool, usd, at=None):
    await pool.execute(
        "insert into llm_calls (stage, provider, model, status, cost_usd, created_at) values ('answer', 'alumnx', 'm', 'ok', $1, $2)",
        usd, at or datetime.now(UTC),
    )


async def test_the_key_stops_at_90_percent(llm, pool, alumnx):
    backup_answers(llm)
    alumnx.usage = {"budget_usd": 0.55, "spent_usd": 0.496}
    reply = await chat(llm, pool).reply("What does the placement plan cost?", [])
    assert reply.kind == "answer" and alumnx.seen == [] and len(llm.providers[1].calls) == 2
    assert {r["reason"] for r in await pool.fetch("select reason from provider_events")} == {"budget"}


async def test_our_own_spending_counts_between_two_looks_at_the_budget(pool, alumnx):
    budget = Budget(pool, alumnx.url, "k")
    alumnx.usage = {"budget_usd": 0.55, "spent_usd": 0.40}
    assert await budget.allows(0.001)
    await spend(pool, 0.10)
    assert not await budget.allows(0.001)  # 0.40 + 0.10 is past 0.495
    status = await budget.status()
    assert status["stopped"] is True and status["spent_usd"] == pytest.approx(0.50) and status["stop_at_usd"] == pytest.approx(0.495)


async def test_a_new_month_opens_the_key_again(pool, alumnx):
    clock = [datetime(2026, 12, 31, 12, tzinfo=UTC)]
    budget = Budget(pool, alumnx.url, "k", now=lambda: clock[0])
    alumnx.usage = {"budget_usd": 0.55, "spent_usd": 0.54}
    assert not await budget.allows(0.001)
    alumnx.usage = {"budget_usd": 0.55, "spent_usd": 0.0}
    clock[0] += timedelta(days=1)
    assert await budget.allows(0.001)


async def test_if_the_usage_page_is_down_our_own_log_decides(pool, alumnx):
    alumnx.usage = None
    budget = Budget(pool, alumnx.url, "k")
    assert await budget.allows(0.001) and (await budget.status())["source"] == "our own log"
    await spend(pool, 0.50)
    assert not await budget.allows(0.001)


async def test_the_alumnx_key_has_its_own_minute_limit_over_all_its_models(llm):
    for model in ("gemini-3.1-flash-lite", "gemini-embedding-2"):
        for _ in range(14):
            assert (await llm.quota.reserve(model, 10, provider="alumnx")).id
    assert (await llm.quota.reserve("gemini-3.1-flash-lite", 10, provider="alumnx")).reason == "minute_limit"
    slot = await llm.quota.reserve("openai/gpt-oss-120b", 10, provider="groq")
    assert slot.id
    await llm.quota.settle(slot.id, Usage(1, 0, 1), "ok")


async def test_the_dashboard_shows_the_budget_and_which_key_answered(app, client, llm, pool, alumnx, monkeypatch):
    app.state.settings.dashboard_passcode = "open"
    app.state.budget, app.state.chat = llm.budget, chat(llm, pool)
    assert (await client.get("/api/dashboard/budget")).status_code == 401
    chat_id = (await client.post("/api/conversations")).json()["id"]
    alumnx.status = 502
    backup_answers(llm)
    await client.post(f"/api/conversations/{chat_id}/messages", json={"text": "What does the placement plan cost?"})
    alumnx.usage = {"budget_usd": 0.55, "spent_usd": 0.11}
    llm.budget._next = datetime.now(UTC)
    await client.post("/api/dashboard/login", json={"passcode": "open"})
    budget = (await client.get("/api/dashboard/budget")).json()
    assert (budget["budget_usd"], budget["spent_usd"], budget["stopped"]) == (0.55, 0.11, False) and "k" not in budget
    [m] = (await client.get(f"/api/dashboard/conversations/{chat_id}")).json()["messages"]
    calls = [s for s in m["steps"] if s["type"] == "call"]
    assert {(c["provider"], c["status"]) for c in calls} == {("alumnx", "failed"), ("groq", "ok")}
    switch = next(s for s in m["steps"] if s["type"] == "switch")
    assert (switch["from_provider"], switch["to_provider"]) == ("alumnx", "groq")
    stages = (await client.get("/api/dashboard/summary")).json()["stages"]
    assert {s["provider"] for s in stages} == {"alumnx", "groq"}
    app.state.budget = None
    assert (await client.get("/api/dashboard/budget")).json() is None
