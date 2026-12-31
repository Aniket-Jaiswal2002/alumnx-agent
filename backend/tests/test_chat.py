from datetime import date

import pytest

from app.chat import NO_MATCH, NO_MODEL_INTRO, REFUSAL, Chat, Classification, KBAnswer
from app.kb import load_sections
from app.llm.base import Overloaded, ProviderError
from app.llm.client import LLM
from app.llm.quota import Quota
from conftest import FakeProvider

KB = Classification(route="kb", category="programs_fees", search_query="", use_resume=False)
QUOTE = "limited to 5 leaders per cohort"
GOOD = KBAnswer(answerable=True, answer="Five leaders.", section_ids=["S3.2"], quote=QUOTE)
DOWN = ProviderError("down", retry=False)


def chat(pool, provider):
    return Chat(LLM([provider], Quota(pool, {}), retry_delay=0, round_delay=0), load_sections())


async def ask(pool, text, *responses, history=()):
    provider = FakeProvider(*responses)
    return await chat(pool, provider).reply(text, list(history)), provider


async def test_a_verified_answer_names_its_source(pool):
    reply, _ = await ask(pool, "How many people join the mentorship?", KB, GOOD)
    assert reply.kind == "answer" and reply.content == "Five leaders."
    assert [(s.id, s.title) for s in reply.sources] == [
        ("S3.2", "Personalised AI Mentorship for Senior Professionals")
    ]
    assert reply.category == "programs_fees"


@pytest.mark.parametrize(
    "bad",
    [
        GOOD.model_copy(update={"answerable": False}),
        GOOD.model_copy(update={"section_ids": ["S9.9"]}),
        GOOD.model_copy(update={"section_ids": []}),
        GOOD.model_copy(update={"quote": "limited to 50 leaders per cohort"}),
        GOOD.model_copy(update={"answer": "  "}),
    ],
)
async def test_an_unverified_answer_becomes_the_fixed_refusal(pool, bad):
    reply, _ = await ask(pool, "Is there a Bangalore office?", KB, bad)
    assert (reply.kind, reply.content, reply.sources) == ("refusal", REFUSAL, [])


async def test_follow_ups_send_the_history_to_both_steps(pool):
    history = [
        {"role": "user", "content": "Tell me about the mentorship"},
        {"role": "assistant", "content": "It is one-on-one with Vijender."},
    ]
    _, provider = await ask(pool, "how much is it?", KB, GOOD, history=history)
    assert len(provider.calls) == 2
    for call in provider.calls:
        assert "Tell me about the mentorship" in str(call["messages"])
        assert "how much is it?" in call["messages"][-1]["content"]


async def test_only_the_last_eight_messages_are_sent(pool):
    history = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"old-{i}"} for i in range(12)]
    _, provider = await ask(pool, "next", KB, GOOD, history=history)
    for call in provider.calls:
        sent = [m["content"] for m in call["messages"] if m["role"] != "system"]
        assert sent[:-1] == [f"old-{i}" for i in range(4, 12)]


async def test_the_long_part_of_the_prompt_is_identical_between_questions(pool):
    _, a = await ask(pool, "one", KB, GOOD)
    _, b = await ask(pool, "two", KB, GOOD)
    assert a.calls[1]["messages"][0] == b.calls[1]["messages"][0]
    assert "[S3.1] AI FDE Accelerator" in a.calls[1]["messages"][0]["content"]


async def test_the_model_is_told_todays_date_outside_the_cached_part(pool):
    _, p = await ask(pool, "when does it start?", KB, GOOD)
    assert str(date.today().year) in p.calls[1]["messages"][-1]["content"]


@pytest.mark.parametrize("route, kind", [("small_talk", "small_talk"), ("off_topic", "off_topic")])
async def test_small_talk_and_off_topic_make_no_answer_call(pool, route, kind):
    reply, provider = await ask(pool, "hello", Classification(route=route, category="other", search_query="", use_resume=False))
    assert reply.kind == kind and reply.content
    assert len(provider.calls) == 1


async def test_no_model_gives_the_closest_section_word_for_word(pool):
    reply, _ = await ask(pool, "Tell me about the personalised mentorship for senior professionals", DOWN, DOWN)
    assert reply.kind == "answer" and [s.id for s in reply.sources] == ["S3.2"]
    assert reply.content.startswith(NO_MODEL_INTRO)
    assert "limited to 5 leaders per cohort" in reply.content


async def test_no_model_and_no_close_section_does_not_claim_the_kb_lacks_the_answer(pool):
    reply, _ = await ask(pool, "What is the weather in Paris?", DOWN, DOWN)
    assert (reply.kind, reply.content) == ("error", NO_MATCH)
    assert "not in the knowledge base" not in NO_MATCH


@pytest.mark.parametrize(
    "text, kind", [("hi", "small_talk"), ("Thank you!", "small_talk"), ("Find AI Engineer jobs", "jobs")]
)
async def test_keyword_rules_choose_the_route_when_only_classify_fails(pool, text, kind):
    reply, _ = await ask(pool, text, DOWN)
    assert reply.kind == kind


async def test_a_question_about_the_jobs_board_or_job_guarantee_is_not_a_job_search(pool):
    reply, provider = await ask(pool, "Do you guarantee a job?", DOWN, GOOD)
    assert reply.kind == "answer" and len(provider.calls) == 2


async def test_no_model_follow_up_uses_the_previous_question(pool):
    history = [
        {"role": "user", "content": "Tell me about the personalised mentorship for senior professionals"},
        {"role": "assistant", "content": "It is one-on-one with Vijender."},
    ]
    reply, _ = await ask(pool, "And how do I do that?", DOWN, DOWN, history=history)
    assert [s.id for s in reply.sources] == ["S3.2"]


async def test_an_answer_waits_for_a_busy_model_instead_of_giving_up(pool):
    reply, _ = await ask(pool, "How many people join the mentorship?", KB, Overloaded("busy"), GOOD)
    assert reply.content == "Five leaders."


async def test_sorting_does_not_wait_for_a_busy_model(pool):
    reply, provider = await ask(pool, "hi", Overloaded("busy"), KB)
    assert reply.kind == "small_talk" and len(provider.calls) == 1


async def test_the_trace_explains_a_verified_answer(pool):
    reply, _ = await ask(pool, "How many people join the mentorship?", KB, GOOD)
    t = reply.trace
    assert (t["route"], t["sorted_by"], t["answered_by"]) == ("kb", "model", "model")
    assert t["check"] == {"result": "passed", "reason": "quote_found", "quote": QUOTE, "section_ids": ["S3.2"], "draft": None}
    assert t["ms"] >= 0


async def test_the_trace_keeps_a_blocked_draft_and_the_reason(pool):
    invented = GOOD.model_copy(update={"quote": "limited to 50 leaders per cohort", "answer": "Fifty leaders."})
    reply, _ = await ask(pool, "How many?", KB, invented)
    assert reply.kind == "refusal"
    check = reply.trace["check"]
    assert (check["result"], check["reason"], check["draft"]) == ("blocked", "quote_not_found", "Fifty leaders.")


async def test_a_model_that_says_it_does_not_know_is_not_counted_as_blocked(pool):
    unknown = KBAnswer(answerable=False, answer="", section_ids=[], quote="")
    reply, _ = await ask(pool, "Refunds?", KB, unknown)
    assert (reply.trace["check"]["result"], reply.trace["check"]["reason"]) == ("declined", "not_in_knowledge_base")


async def test_the_trace_shows_when_no_model_was_available(pool):
    reply, _ = await ask(pool, "What does the Accelerator cost?", DOWN, DOWN)
    assert (reply.trace["sorted_by"], reply.trace["answered_by"]) == ("keywords", "closest_section")
    reply, _ = await ask(pool, "zebra quantum", DOWN, DOWN)
    assert reply.kind == "error" and reply.trace["answered_by"] == "busy"


async def test_fixed_replies_have_a_trace_without_a_check(pool):
    reply, _ = await ask(pool, "hello", Classification(route="small_talk", category="other", search_query="", use_resume=False))
    assert reply.trace["answered_by"] == "fixed_reply" and reply.trace["check"] is None


@pytest.mark.parametrize("answer, section, quote, result", [
    ("Alumnx AI Labs does not have an office in Mumbai. Our office is in Hyderabad.", "S1", "5th Floor, CS Coworking Spaces, Whitefields", "blocked"),
    ("We don't currently offer instalments.", "S3", "₹25,000 incl. GST (₹21,186 + 18% GST)", "blocked"),
    ("There are no discounts for students.", "S3", "₹25,000 incl. GST (₹21,186 + 18% GST)", "blocked"),
    ("We do not offer a job guarantee.", "S3.1", "We do not guarantee a job.", "passed"),
    ("Our office is in Hyderabad. We do not have information about a Mumbai office.", "S1", "5th Floor, CS Coworking Spaces, Whitefields", "passed"),
    ("You do not need prior AI experience.", "S3.1", "you should be comfortable programming", "passed"),
])
async def test_a_no_needs_a_quote_that_says_no(pool, answer, section, quote, result):
    given = KBAnswer(answerable=True, answer=answer, section_ids=[section], quote=quote)
    reply, _ = await ask(pool, "?", KB, given)
    assert reply.trace["check"]["result"] == result
    if result == "blocked":
        assert reply.kind == "refusal" and reply.trace["check"]["reason"] == "unproven_no"
