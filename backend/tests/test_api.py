import asyncio
import json
from uuid import uuid4

import pytest

from app.chat import Chat, Classification, KBAnswer
from app.kb import load_sections
from app.llm.base import Usage
from app.llm.client import LLM
from app.llm.quota import Quota
from app.main import create_app
from conftest import FakeProvider, browser

KB = Classification(route="kb", category="programs_fees", search_query="", use_resume=False)
GOOD = KBAnswer(
    answerable=True, answer="Five leaders.", quotes=[{"text": "limited to 5 leaders per cohort", "section_id": "S3.2"}], main_question_answered=True
)


@pytest.fixture
def model(app):
    """Queue model results with model.queue.extend([...])."""
    provider = FakeProvider()
    app.state.chat = Chat(LLM([provider], Quota(app.state.pool, {}), retry_delay=0), load_sections())
    return provider


async def new_chat(client):
    return (await client.post("/api/conversations")).json()["id"]


async def send(client, chat_id, text="How many people join the mentorship?", **extra):
    body = json.dumps({"text": text} | extra)
    return await client.post(
        f"/api/conversations/{chat_id}/messages", content=body, headers={"content-type": "application/json"}
    )


async def test_a_question_is_answered_saved_and_costed(client, model):
    model.queue += [(KB, Usage(300, 0, 20)), (GOOD, Usage(7000, 6000, 80))]
    chat_id = await new_chat(client)
    reply = (await send(client, chat_id)).json()
    assert reply["content"].startswith("Five leaders.") and reply["kind"] == "answer"
    assert reply["sources"] == [{"id": "S3.2", "title": "Personalised AI Mentorship for Senior Professionals", "quotes": ["limited to 5 leaders per cohort"]}]
    assert reply["usage"]["tokens"] == 7400
    assert reply["usage"]["cost_usd"] == pytest.approx(0.0006 + 0.00255)

    saved = (await client.get(f"/api/conversations/{chat_id}")).json()
    assert [m["role"] for m in saved["messages"]] == ["user", "assistant"]
    assert saved["messages"][1] == reply
    assert saved["title"] == "How many people join the mentorship?"
    assert saved["usage"]["tokens"] == 7400


async def test_long_first_messages_make_short_titles(client, model):
    model.queue += [KB, GOOD]
    chat_id = await new_chat(client)
    await send(client, chat_id, "word " * 30)
    [listed] = (await client.get("/api/conversations")).json()
    assert len(listed["title"]) <= 40


async def test_unused_chats_are_not_listed(client):
    await new_chat(client)
    assert (await client.get("/api/conversations")).json() == []


async def test_another_browser_cannot_see_or_use_a_conversation(app, client, model):
    model.queue += [KB, GOOD]
    chat_id = await new_chat(client)
    await send(client, chat_id)
    async with browser(app) as stranger:
        assert (await stranger.get(f"/api/conversations/{chat_id}")).status_code == 404
        assert (await send(stranger, chat_id)).status_code == 404
        assert (await stranger.get("/api/conversations")).json() == []


async def test_a_forged_cookie_is_ignored(app, client, model):
    model.queue += [KB, GOOD]
    chat_id = await new_chat(client)
    await send(client, chat_id)
    bid = await app.state.pool.fetchval("select browser_id from conversations")
    async with browser(app) as stranger:
        stranger.cookies.set("bid", str(bid))
        assert (await stranger.get(f"/api/conversations/{chat_id}")).status_code == 404


async def test_history_survives_a_restart(settings, client, model):
    model.queue += [KB, GOOD]
    chat_id = await new_chat(client)
    await send(client, chat_id)
    restarted = create_app(settings)
    async with restarted.router.lifespan_context(restarted), browser(restarted) as again:
        again.cookies = client.cookies
        assert [c["id"] for c in (await again.get("/api/conversations")).json()] == [chat_id]


@pytest.mark.parametrize(
    "text, detail",
    [("", "Please type a message."), ("  \n ", "Please type a message."),
     ("x" * 2001, "Please keep messages under 2,000 characters."), ("a\x00b", "Please type a message in plain text."),
     ("half an emoji \ud83d", "Please type a message in plain text.")],
)
async def test_empty_long_and_unsafe_messages_are_stopped_before_the_model(client, model, text, detail):
    r = await send(client, await new_chat(client), text)
    assert r.status_code == 422 and r.json()["detail"] == detail
    assert model.calls == []


async def test_a_2000_character_message_is_accepted(client, model):
    model.queue += [KB, GOOD]
    assert (await send(client, await new_chat(client), "x" * 2000)).status_code == 200


async def test_the_21st_message_in_ten_minutes_is_refused(client, model):
    small = Classification(route="small_talk", category="other", search_query="", use_resume=False)
    model.queue += [small] * 21
    chats = [await new_chat(client), await new_chat(client)]
    for i in range(20):
        assert (await send(client, chats[i % 2], "hi")).status_code == 200
    r = await send(client, chats[0], "hi")
    assert r.status_code == 429
    assert r.json()["detail"] == "You've sent a lot of messages. Please wait a few minutes and try again."


async def test_simultaneous_chats_cannot_get_past_the_limit(client, model):
    model.queue += [Classification(route="small_talk", category="other", search_query="", use_resume=False)] * 30
    chats = [await new_chat(client) for _ in range(30)]
    codes = [r.status_code for r in await asyncio.gather(*(send(client, c, "hi") for c in chats))]
    assert codes.count(200) == 20 and codes.count(429) == 10


async def test_sending_the_same_message_again_returns_the_saved_reply(client, model):
    model.queue += [KB, GOOD]
    chat_id, message_id = await new_chat(client), str(uuid4())
    first = await send(client, chat_id, id=message_id)
    again = await send(client, chat_id, id=message_id)
    assert again.status_code == 200 and again.json() == first.json()
    assert len((await client.get(f"/api/conversations/{chat_id}")).json()["messages"]) == 2
    assert len(model.calls) == 2


async def test_a_retry_while_the_first_is_still_running_waits_for_it(client, model):
    model.queue += [KB, GOOD]
    chat_id, message_id = await new_chat(client), str(uuid4())
    a, b = await asyncio.gather(send(client, chat_id, id=message_id), send(client, chat_id, id=message_id))
    assert a.json() == b.json() and len(model.calls) == 2


async def test_a_message_id_from_another_chat_is_rejected(app, client, model):
    model.queue += [KB, GOOD]
    message_id = str(uuid4())
    await send(client, await new_chat(client), id=message_id)
    async with browser(app) as stranger:
        r = await send(stranger, await new_chat(stranger), id=message_id)
    assert r.status_code == 409 and "Five leaders" not in r.text


async def test_context_from_earlier_messages_reaches_the_model(client, model):
    model.queue += [KB, GOOD, KB, GOOD]
    chat_id = await new_chat(client)
    await send(client, chat_id, "Tell me about the mentorship")
    await send(client, chat_id, "how much is it?")
    sent = [m["content"] for m in model.calls[-1]["messages"][1:]]
    assert sent[0] == "Tell me about the mentorship" and sent[1].startswith("Five leaders.") and "how much is it?" in sent[2]


async def test_double_sends_are_handled_one_at_a_time(client, model):
    model.queue += [KB, GOOD, KB, GOOD]
    chat_id = await new_chat(client)
    await asyncio.gather(send(client, chat_id, "first"), send(client, chat_id, "second"))
    saved = (await client.get(f"/api/conversations/{chat_id}")).json()["messages"]
    assert [m["role"] for m in saved] == ["user", "assistant", "user", "assistant"]


async def test_an_unexpected_failure_gives_a_friendly_saved_reply(app, client, model):
    async def broken(*a, **k):
        raise RuntimeError("secret detail")

    app.state.chat.reply = broken
    chat_id = await new_chat(client)
    r = await send(client, chat_id)
    assert r.status_code == 200 and r.json()["kind"] == "error"
    assert "secret" not in r.text
    assert len((await client.get(f"/api/conversations/{chat_id}")).json()["messages"]) == 2


async def test_the_browser_cookie_is_protected(settings, client):
    r = await client.post("/api/conversations")
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "secure" not in cookie
    live = create_app(settings.model_copy(update={"cookie_secure": True}))
    async with live.router.lifespan_context(live), browser(live) as c:
        assert "secure" in (await c.post("/api/conversations")).headers["set-cookie"].lower()


async def test_only_starting_a_chat_sets_the_cookie(client):
    """Otherwise two first requests at once could each get a different one, and the chat would be lost."""
    r = await client.get("/api/conversations")
    assert r.json() == [] and "set-cookie" not in r.headers


async def test_the_trace_is_saved_but_never_sent_to_the_chat(client, model, app):
    chat_id = await new_chat(client)
    model.queue.extend([KB, GOOD])
    reply = (await send(client, chat_id)).json()
    assert "trace" not in reply and "trace" not in (await client.get(f"/api/conversations/{chat_id}")).text
    meta = await app.state.pool.fetchval("select meta from messages where role = 'assistant'")
    assert meta["trace"]["route"] == "kb"
