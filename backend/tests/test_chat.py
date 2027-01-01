from datetime import date

import pytest

from app.chat import CONTACT, FIND_JOBS, JOIN, NO_MATCH, NO_MODEL_INTRO, REFUSAL, Chat, Classification, KBAnswer
from app.kb import load_sections
from app.llm.base import Overloaded, ProviderError
from app.llm.client import LLM
from app.llm.quota import Quota
from conftest import FakeProvider

KB = Classification(route="kb", category="programs_fees", search_query="", use_resume=False)
QUOTE = "limited to 5 leaders per cohort"
GOOD = KBAnswer(answerable=True, answer="Five leaders.", quotes=[{"text": QUOTE, "section_id": "S3.2"}], main_question_answered=True)
DOWN = ProviderError("down", retry=False)


def told(answer, *quotes, main=True):
    return KBAnswer(answerable=True, quotes=[{"text": t, "section_id": s} for t, s in quotes], answer=answer, main_question_answered=main)


def chat(pool, provider):
    return Chat(LLM([provider], Quota(pool, {}), retry_delay=0, round_delay=0), load_sections())


async def ask(pool, text, *responses, history=()):
    provider = FakeProvider(*responses)
    return await chat(pool, provider).reply(text, list(history)), provider


async def test_a_verified_answer_names_its_source(pool):
    reply, _ = await ask(pool, "How many people join the mentorship?", KB, GOOD)
    assert reply.kind == "answer" and reply.content == f"Five leaders.\n\n{JOIN}"
    assert [(s.id, s.title) for s in reply.sources] == [
        ("S3.2", "Personalised AI Mentorship for Senior Professionals")
    ]
    assert reply.category == "programs_fees"


@pytest.mark.parametrize(
    "bad",
    [
        GOOD.model_copy(update={"answerable": False}),
        told("Five leaders.", (QUOTE, "S9.9")),
        told("Five leaders."),
        told("Five leaders.", ("limited to 50 leaders per cohort", "S3.2")),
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
    assert reply.content.startswith("Five leaders.")


async def test_sorting_does_not_wait_for_a_busy_model(pool):
    reply, provider = await ask(pool, "hi", Overloaded("busy"), KB)
    assert reply.kind == "small_talk" and len(provider.calls) == 1


async def test_the_trace_explains_a_verified_answer(pool):
    reply, _ = await ask(pool, "How many people join the mentorship?", KB, GOOD)
    t = reply.trace
    assert (t["route"], t["sorted_by"], t["answered_by"]) == ("kb", "model", "model")
    assert t["check"] == {
        "result": "passed", "reason": "quote_found", "main_answered": True, "dropped": [], "missing": [], "draft": None,
        "quotes": [{"text": QUOTE, "section_id": "S3.2", "result": "passed", "reason": "quote_found"}],
    }
    assert t["ms"] >= 0


async def test_the_trace_keeps_a_blocked_draft_and_the_reason(pool):
    invented = told("Fifty leaders.", ("limited to 50 leaders per cohort", "S3.2"))
    reply, _ = await ask(pool, "How many?", KB, invented)
    assert reply.kind == "refusal"
    check = reply.trace["check"]
    assert (check["result"], check["reason"], check["draft"]) == ("blocked", "quote_not_found", "Fifty leaders.")


async def test_a_model_that_says_it_does_not_know_is_not_counted_as_blocked(pool):
    unknown = KBAnswer(answerable=False, answer="", quotes=[], main_question_answered=False)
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
    given = KBAnswer(answerable=True, answer=answer, quotes=[{"text": quote, "section_id": section}], main_question_answered=True)
    reply, _ = await ask(pool, "?", KB, given)
    assert reply.trace["check"]["result"] == result
    if result == "blocked":
        assert reply.kind == "refusal" and reply.trace["check"]["reason"] == "unproven_no"


# --- 1 Jan: every figure needs its own checked quote

STANDARD, PLACEMENT, DATES = ("Standard (₹20,060 incl. GST)", "S3.1"), ("With Placement Support (₹25,000 incl. GST)", "S3.1"), ("18 Jan to 26 Feb 2027", "S3.1")
FEES = "The Standard plan costs ₹20,060 and the one with Placement Support ₹25,000. The next batch starts on 18 Jan 2027."
ASKED = "What do the plans cost and when does it start?"


async def test_every_figure_in_an_answer_is_shown_with_its_quote(pool):
    reply, provider = await ask(pool, ASKED, KB, told(FEES, STANDARD, PLACEMENT, DATES))
    assert reply.content.startswith(FEES) and len(provider.calls) == 2
    assert [(s.id, s.quotes) for s in reply.sources] == [("S3.1", [STANDARD[0], PLACEMENT[0], DATES[0]])]
    assert [q["result"] for q in reply.trace["check"]["quotes"]] == ["passed"] * 3


async def test_quotes_from_two_sections_give_two_sources(pool):
    reply, _ = await ask(pool, ASKED, KB, told("₹20,060 from 18 Jan 2027.", ("₹20,060 incl. GST", "S3"), DATES))
    assert [(s.id, s.quotes) for s in reply.sources] == [("S3", ["₹20,060 incl. GST"]), ("S3.1", [DATES[0]])]


async def test_the_live_finding_is_repaired_once(pool):
    """It showed two prices and a date with only the date quoted."""
    reply, provider = await ask(pool, ASKED, KB, told(FEES, DATES), told(FEES, STANDARD, PLACEMENT, DATES))
    assert reply.content.startswith(FEES) and len(reply.sources[0].quotes) == 3 and reply.trace["check"]["retried"]
    assert "₹20,060, ₹25,000" in provider.calls[2]["messages"][-1]["content"]


async def test_a_claim_still_without_a_quote_is_dropped(pool):
    reply, _ = await ask(pool, ASKED, KB, told(FEES, DATES), told(FEES, DATES))
    assert reply.content.startswith("The next batch starts on 18 Jan 2027.") and "₹" not in reply.content
    check = reply.trace["check"]
    assert (check["result"], check["reason"], check["missing"], check["draft"]) == ("passed", "claims_dropped", ["₹20,060", "₹25,000"], FEES)


async def test_an_answer_with_no_quoted_figure_left_is_blocked(pool):
    wrong = told("The Standard plan costs ₹999.", DATES)
    reply, provider = await ask(pool, "How much is the Standard plan?", KB, wrong, wrong)
    assert (reply.kind, reply.trace["check"]["reason"]) == ("refusal", "figure_not_quoted") and len(provider.calls) == 3


async def test_one_invented_quote_among_real_ones_still_blocks(pool):
    bad = told("₹25,000, payable in instalments.", PLACEMENT, ("payable in twelve monthly instalments", "S3.1"))
    reply, _ = await ask(pool, "Instalments?", KB, bad, bad)
    assert reply.kind == "refusal"
    assert [(q["result"], q["reason"]) for q in reply.trace["check"]["quotes"]] == [("passed", "quote_found"), ("failed", "quote_not_found")]


# --- the contact line, and one next step

GAP = "The knowledge base lists our fees but doesn't mention instalments. The Standard plan is ₹20,060."


async def test_the_contact_line_is_only_for_a_main_question_without_an_answer(pool):
    side = told("The Standard plan is ₹20,060. The knowledge base doesn't mention a later batch.", STANDARD)
    reply, _ = await ask(pool, "What does it cost?", KB, side)
    assert CONTACT not in reply.content
    reply, _ = await ask(pool, "Instalments?", KB, told(GAP, STANDARD, main=False))
    assert reply.content == f"{GAP}\n\n{CONTACT}"  # and no next step on top


async def test_a_next_step_comes_once_and_only_after_program_answers(pool):
    good = told("The Standard plan is ₹20,060.", STANDARD)
    first, _ = await ask(pool, "Cost?", KB, good)
    assert first.content.endswith(JOIN)
    before = [{"role": "user", "content": "Cost?"}, {"role": "assistant", "content": first.content}]
    again, _ = await ask(pool, "Cost?", KB, good, history=before)
    assert again.content == "The Standard plan is ₹20,060."  # no job search here to offer
    other, _ = await ask(pool, "Who?", KB.model_copy(update={"category": "founder_company"}), good)
    assert JOIN not in other.content


def test_the_second_program_answer_offers_jobs_instead():
    from app.chat import next_step
    first, second = [{"role": "assistant", "content": JOIN}], [{"role": "assistant", "content": JOIN}, {"role": "assistant", "content": FIND_JOBS}]
    assert next_step("x", [], True) == JOIN and next_step("x", first, True) == FIND_JOBS and next_step("x", second, True) == ""
    assert next_step("x", first, False) == ""


def test_the_next_step_holds_no_link_and_a_number_from_the_knowledge_base():
    assert "Message us on WhatsApp at +91 99490 14298" in " ".join(s.text for s in load_sections().values())
    assert "+91 99490 14298" in JOIN and not any(x in JOIN + FIND_JOBS for x in ("http", "www", ".com"))
