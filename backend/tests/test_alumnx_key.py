"""The organiser's key logs everything it is sent. Resume text must never reach it, and it must stop before its budget ends."""
import json
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app import services
from app.chat import Chat, Classification
from app.kb import load_sections
from app.llm.base import LLMUnavailable, Usage
from app.llm.budget import Budget
from app.privacy import SHARED_STAGES, looks_personal
from app.retrieval import DIMENSIONS, Retriever

RESUME = "PRIYA SHARMA\nBackend engineer, 6 years. Skills: Java, Spring Boot, Kafka.\n" + "Built payment services at a bank in Pune. " * 20
KB = {"route": "kb", "category": "programs_fees", "search_query": "accelerator fee"}
ANSWER = {
    "answerable": True, "answer": "₹25,000.", "section_ids": ["S3.1"], "quote": "With Placement Support (₹25,000 incl. GST)",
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
def own(monkeypatch):
    server = Google()
    monkeypatch.setattr(services, "OWN_GEMINI_URL", server.url)
    yield server
    server.shutdown()


@pytest.fixture
def llm(pool, settings, alumnx, own):
    keys = settings.model_copy(update={"gemini_fde_talent_hunt_key": "shared", "gemini_api_key": "mine"})
    llm = services.build_llm(keys, pool)
    llm._retry_delay = 0
    return llm


def chat(llm, pool):
    return Chat(llm, load_sections(), Retriever(pool, llm))


async def test_a_plain_question_uses_only_the_alumnx_key(llm, pool, alumnx, own):
    reply = await chat(llm, pool).reply("What does the placement plan cost?", [])
    assert reply.kind == "answer" and len(alumnx.seen) == 3 and own.seen == []
    assert {r["provider"] for r in await pool.fetch("select provider from llm_calls")} == {"alumnx"}


@pytest.mark.parametrize("stage", ["resume_extract", "rerank", "a_stage_added_later"])
async def test_only_listed_stages_may_use_the_alumnx_key(llm, alumnx, own, stage):
    await llm.complete(stage, [{"role": "user", "content": "short"}], Classification)
    assert alumnx.seen == [] and len(own.seen) == 1


async def test_a_resume_is_not_sent_to_the_alumnx_key_even_when_everything_else_is_down(llm, alumnx, own):
    own.status = 500
    for stage in ("resume_extract", "rerank", *SHARED_STAGES - {"embed"}):
        with pytest.raises(LLMUnavailable):
            await llm.complete(stage, [{"role": "user", "content": RESUME}], Classification)
    assert await llm.embed(RESUME) is None
    assert own.seen and alumnx.seen == []


async def test_a_resume_pasted_into_the_chat_stays_off_the_alumnx_key(llm, pool, alumnx, own):
    reply = await chat(llm, pool).reply(RESUME, [])
    assert alumnx.seen == [] and len(own.seen) == 3 and reply.trace["private"] is True


async def test_a_question_after_a_resume_or_job_search_stays_off_it_too(llm, pool, alumnx, own):
    for history in (
        [{"role": "user", "content": RESUME, "kind": None}, {"role": "assistant", "content": "Thanks.", "kind": "answer"}],
        [{"role": "assistant", "content": "This fits your Kafka work at the bank.", "kind": "jobs"}],
    ):
        await chat(llm, pool).reply("What does the placement plan cost?", history)
    assert alumnx.seen == [] and len(own.seen) == 6


@pytest.mark.parametrize("text", [
    "mail me at priya.s@gmail.com", "call 98765 43210", "+91-98765-43210 is my number", "linkedin.com/in/priya-s", RESUME,
])
def test_personal_details_are_noticed(text):
    assert looks_personal(text)


@pytest.mark.parametrize("text", [
    "What does the Accelerator cost? Is it ₹25,000?", "Is support@alumnx.com or +91 99490 14298 the right contact?",
    "Does it run 18 Jan to 26 Feb 2027, 9 to 10 PM?", "Is linkedin.com/in/vijenderp the founder?",
])
def test_ordinary_questions_are_not(text):
    assert not looks_personal(text)


async def test_the_order_is_alumnx_then_own_key_then_groq(settings, pool):
    keys = settings.model_copy(update={"gemini_fde_talent_hunt_key": "a", "gemini_api_key": "b", "groq_api_key": "c"})
    providers = services.build_llm(keys, pool).providers
    assert [(p.name, p.model_for("answer")) for p in providers] == [
        ("alumnx", "gemini-3.1-flash-lite"), ("gemini", "gemini-3.1-flash-lite"),
        ("groq", "openai/gpt-oss-120b"), ("gemini", "gemini-helium"),
    ]
    assert [p.name for p in services.build_llm(keys, pool, fallback=False).providers] == ["alumnx"]


@pytest.mark.parametrize("status, error, reason", [
    (502, "Upstream error", "overloaded"), (429, "Monthly budget used up", "budget"), (401, "Wrong key", "error"),
])
async def test_when_the_alumnx_key_fails_the_own_key_answers_and_the_trace_says_so(llm, pool, alumnx, own, status, error, reason):
    alumnx.status, alumnx.error = status, error
    reply = await chat(llm, pool).reply("What does the placement plan cost?", [])
    assert reply.kind == "answer"
    events = await pool.fetch("select stage, from_provider, to_provider, reason from provider_events order by created_at")
    assert [tuple(e) for e in events][0] == ("classify", "alumnx", "gemini", reason)
    assert {e["stage"] for e in events} == {"classify", "embed", "answer"}


async def test_a_timeout_on_one_key_does_not_pause_the_other(llm, alumnx, own):
    llm._paused_until[("alumnx", "gemini-3.1-flash-lite")] = float("inf")
    await llm.complete("classify", [{"role": "user", "content": "hi"}], Classification)
    assert alumnx.seen == [] and len(own.seen) == 1


async def spend(pool, usd, at=None):
    await pool.execute(
        "insert into llm_calls (stage, provider, model, status, cost_usd, created_at) values ('answer', 'alumnx', 'm', 'ok', $1, $2)",
        usd, at or datetime.now(UTC),
    )


async def test_the_key_stops_at_90_percent(llm, pool, alumnx, own):
    alumnx.usage = {"budget_usd": 0.55, "spent_usd": 0.496}
    reply = await chat(llm, pool).reply("What does the placement plan cost?", [])
    assert reply.kind == "answer" and alumnx.seen == [] and len(own.seen) == 3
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
    slot = await llm.quota.reserve("gemini-3.1-flash-lite", 10, provider="gemini")
    assert slot.id
    await llm.quota.settle(slot.id, Usage(1, 0, 1), "ok")


async def test_the_dashboard_shows_the_budget_and_which_key_answered(app, client, llm, pool, alumnx, monkeypatch):
    app.state.settings.dashboard_passcode = "open"
    app.state.budget, app.state.chat = llm.budget, chat(llm, pool)
    assert (await client.get("/api/dashboard/budget")).status_code == 401
    chat_id = (await client.post("/api/conversations")).json()["id"]
    alumnx.status = 502
    await client.post(f"/api/conversations/{chat_id}/messages", json={"text": "What does the placement plan cost?"})
    alumnx.usage = {"budget_usd": 0.55, "spent_usd": 0.11}
    llm.budget._next = datetime.now(UTC)
    await client.post("/api/dashboard/login", json={"passcode": "open"})
    budget = (await client.get("/api/dashboard/budget")).json()
    assert (budget["budget_usd"], budget["spent_usd"], budget["stopped"]) == (0.55, 0.11, False) and "k" not in budget
    [m] = (await client.get(f"/api/dashboard/conversations/{chat_id}")).json()["messages"]
    calls = [s for s in m["steps"] if s["type"] == "call"]
    assert {(c["provider"], c["status"]) for c in calls} == {("alumnx", "failed"), ("gemini", "ok")} and m["private"] is False
    switch = next(s for s in m["steps"] if s["type"] == "switch")
    assert (switch["from_provider"], switch["to_provider"]) == ("alumnx", "gemini")
    stages = (await client.get("/api/dashboard/summary")).json()["stages"]
    assert {s["provider"] for s in stages} == {"alumnx", "gemini"}
    app.state.budget = None
    assert (await client.get("/api/dashboard/budget")).json() is None


SHORT = "Test Person, Pune. Java Developer at Sample Corp, 2021-2024. Skills: Java, Spring Boot. B.Tech CSE. Find me jobs"


@pytest.mark.parametrize("text", [
    SHORT, "Skills: Java, Kafka", "I am a backend developer in Pune", "I have 6 years of experience in Java", "I worked at Sample Bank as an analyst",
    "Data Analyst, Sample Foods, 2019 - 2022", "my name is Test Person", "Here is my resume", "(408) 555-2019", "+1 415 555 2019", "040-2765 1998",
    "98765 - 43210", "98765 \u2013 43210", "98765/43210",
])
def test_short_personal_messages_are_noticed(text):
    assert looks_personal(text)


def test_no_eval_question_is_taken_for_a_resume():
    from app.evals import load_questions
    assert [q["question"] for q in load_questions() if looks_personal(q["question"])] == []


async def test_a_short_pasted_resume_keeps_the_whole_chat_off_the_alumnx_key(app, client, llm, pool, alumnx, own):
    app.state.chat = chat(llm, pool)
    chat_id = (await client.post("/api/conversations")).json()["id"]
    for text in (SHORT, *["What does the placement plan cost?"] * 6):  # far past the 8 messages a model is shown
        assert (await client.post(f"/api/conversations/{chat_id}/messages", json={"text": text})).status_code == 200
    assert alumnx.seen == [] and len(own.seen) == 21
