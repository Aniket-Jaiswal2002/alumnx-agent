"""Human feedback and AI-evaluated sentiment. They are stored apart and never added together."""
import json
from uuid import uuid4

import pytest

from app import dashboard
from app.chat import Chat, Classification, KBAnswer
from app.kb import load_sections
from app.llm.base import ProviderError
from app.llm.client import LLM
from app.llm.quota import Quota
from app.sentiment import Sentiment, SentimentResult
from conftest import FakeProvider, browser

KB = Classification(route="kb", category="programs_fees", search_query="", use_resume=False)
GOOD = KBAnswer(answerable=True, answer="Five leaders.", quotes=[{"text": "limited to 5 leaders per cohort", "section_id": "S3.2"}], main_question_answered=True)
HAPPY = SentimentResult(value="happy", reason="They said thanks.")
SAD = SentimentResult(value="not_happy", reason="They asked twice.")
NO_COUNTS = {"happy": 0, "neutral": 0, "not_happy": 0}


@pytest.fixture
def settings(settings):
    dashboard.wrong_tries.clear()
    return settings.model_copy(update={"dashboard_passcode": "open"})


def scorer(pool, *results):
    provider = FakeProvider(*results)
    return Sentiment(pool, LLM([provider], Quota(pool, {}), retry_delay=0)), provider


async def talk(app, client, text="How many join?", chat_id=None):
    """One question and its answer. Returns the chat's id and the reply."""
    app.state.chat = Chat(LLM([FakeProvider(KB, GOOD)], Quota(app.state.pool, {}), retry_delay=0), load_sections())
    chat_id = chat_id or (await client.post("/api/conversations")).json()["id"]
    return chat_id, (await client.post(f"/api/conversations/{chat_id}/messages", json={"text": text})).json()


async def rate(client, message_id, value):
    return await client.put(f"/api/messages/{message_id}/feedback", json={"value": value})


async def test_feedback_is_saved_changed_and_taken_back(app, client, pool):
    chat_id, reply = await talk(app, client)
    for value in ("happy", "not_happy"):
        assert (await rate(client, reply["id"], value)).json() == {"value": value}
        assert (await client.get(f"/api/conversations/{chat_id}")).json()["messages"][1]["feedback"] == value
    assert await pool.fetchval("select count(*) from feedback") == 1
    assert (await rate(client, reply["id"], None)).json() == {"value": None}
    assert await pool.fetchval("select count(*) from feedback") == 0


async def test_only_the_owner_can_rate_and_only_a_reply(app, client, pool):
    chat_id, reply = await talk(app, client)
    async with browser(app) as other:
        assert (await rate(other, reply["id"], "happy")).status_code == 404
    question = (await client.get(f"/api/conversations/{chat_id}")).json()["messages"][0]
    assert (await rate(client, question["id"], "happy")).status_code == 404
    assert (await rate(client, uuid4(), "happy")).status_code == 404
    assert (await rate(client, reply["id"], "great")).status_code == 422
    assert await pool.fetchval("select count(*) from feedback") == 0


async def test_a_quiet_chat_is_scored_once_and_again_after_new_messages(app, client, pool):
    chat_id, _ = await talk(app, client, "How many join? Mail me at asha@example.com")
    sentiment, provider = scorer(pool, HAPPY, SAD)
    assert await sentiment.score_pending(idle_minutes=10) == 0  # still going on
    assert await sentiment.score_pending(idle_minutes=0) == 1
    assert await sentiment.score_pending(idle_minutes=0) == 0
    sent = json.dumps(provider.calls[0]["messages"])
    assert "How many join?" in sent and "Five leaders." in sent and "asha@" not in sent
    await talk(app, client, "I asked how many!", chat_id)
    assert await sentiment.score_pending(idle_minutes=0) == 1
    [row] = await pool.fetch("select * from sentiment")
    assert (row["value"], row["reason"]) == ("not_happy", "They asked twice.")
    assert await pool.fetchval("select count(*) from feedback") == 0


async def test_a_chat_with_human_feedback_is_never_scored(app, client, pool):
    _, reply = await talk(app, client)
    await rate(client, reply["id"], "neutral")
    sentiment, provider = scorer(pool)
    assert await sentiment.score_pending(idle_minutes=0) == 0 and provider.calls == []


async def test_a_model_failure_leaves_the_chat_for_later(app, client, pool):
    await talk(app, client)
    sentiment, _ = scorer(pool, ProviderError("down", retry=False), HAPPY)
    assert await sentiment.score_pending(idle_minutes=0) == 0
    assert await sentiment.score_pending(idle_minutes=0) == 1


async def test_the_dashboard_keeps_human_and_ai_apart(app, client, pool):
    _, rated = await talk(app, client)
    await talk(app, client)
    chat_id, both = await talk(app, client)
    await rate(client, rated["id"], "happy")
    sentiment, _ = scorer(pool, SAD, SAD)
    assert await sentiment.score_pending(idle_minutes=0) == 2
    await rate(client, both["id"], "neutral")  # a person's own word replaces the AI's guess about that chat
    await client.post("/api/dashboard/login", json={"passcode": "open"})
    s = (await client.get("/api/dashboard/summary")).json()
    human, ai = NO_COUNTS | {"happy": 1, "neutral": 1}, NO_COUNTS | {"not_happy": 1}
    assert (s["human_feedback"], s["ai_sentiment"]) == (human, ai)
    [day] = s["satisfaction_days"]
    assert (day["human"], day["ai"]) == (human, ai)
    assert s["categories"] == [{"category": "programs_fees", "count": 3}]
    assert s["today"]["messages"] == 3 and s["scoring_cost_usd"] > 0
    chat = (await client.get(f"/api/dashboard/conversations/{chat_id}")).json()
    assert chat["messages"][0]["feedback"] == "neutral" and chat["ai_sentiment"] == {"value": "not_happy", "reason": "They asked twice.", "counted": False}


async def test_opening_the_dashboard_and_new_messages_start_the_scoring(app, client, pool):
    app.state.sentiment, provider = scorer(pool, HAPPY, SAD)
    await talk(app, client)
    await pool.execute("update messages set created_at = created_at - interval '1 hour'")
    await client.post("/api/dashboard/login", json={"passcode": "open"})
    await client.get("/api/dashboard/summary")
    await app.state.sentiment.finish()
    assert await pool.fetchval("select value from sentiment") == "happy"
    await talk(app, client)
    await pool.execute("update messages set created_at = created_at - interval '1 hour' where conversation_id not in (select conversation_id from sentiment)")
    await talk(app, client)
    await app.state.sentiment.finish()
    assert await pool.fetchval("select count(*) from sentiment") == 2


async def test_each_step_says_when_it_started_and_a_source_carries_its_quote(app, client):
    chat_id, reply = await talk(app, client)
    assert reply["sources"][0]["quotes"] == ["limited to 5 leaders per cohort"]
    await client.post("/api/dashboard/login", json={"passcode": "open"})
    [m] = (await client.get(f"/api/dashboard/conversations/{chat_id}")).json()["messages"]
    starts = [s["start_ms"] for s in m["steps"] if s["type"] != "work"]
    assert starts == sorted(starts) and starts[0] >= 0
