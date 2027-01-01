import pytest

from app.chat import NOT_COVERED
from app.facts import facts, keep_quoted, unquoted

STANDARD, PLACEMENT, DATES = "Standard (₹20,060 incl. GST)", "With Placement Support (₹25,000 incl. GST)", "18 Jan to 26 Feb 2027"


@pytest.mark.parametrize("said, quote, missing", [
    ("₹20,060 and ₹25,000, from 18 Jan 2027", DATES, ["₹20,060", "₹25,000"]),  # the live finding
    ("It starts on January 18, 2027 and ends on 26th February 2027", DATES, []),
    ("It starts on 18 Jan 2028", DATES, ["2028"]), ("It starts on 19 Jan", DATES, ["19 Jan"]), ("It ends on 18 Feb", DATES, ["18 Feb"]),
    ("It costs Rs. 25,000", PLACEMENT, []), ("It costs ₹25,000", "₹1,25,000 per participant", ["₹25,000"]), ("It costs 25k rupees", PLACEMENT, []),
    ("It costs ₹5", "limited to 5 leaders per cohort", ["₹5"]), ("It has 18% GST", "₹17,000 + 18% GST", []), ("GST is 12%", "₹17,000 + 18% GST", ["12%"]),
    ("From 9 PM to 10 PM", "Mon to Fri, 9 to 10 PM IST", []), ("From 9:00 p.m. to 10:00 p.m.", "Mon to Fri, 9 to 10 PM IST", []),
    ("From 9 to 10 AM", "Mon to Fri, 9 to 10 PM IST", ["9 to 10 AM", "9 to 10 AM"]), ("raat 9 se 10 PM tak", "Mon to Fri, 9 to 10 PM IST", []),
    ("11 AM to 1 PM and 5 PM to 7 PM", "Mon to Fri, 11 AM to 1 PM and 5 to 7 PM IST", []), ("7:30 to 8 PM", "Mon to Fri, 7:30 to 8 PM IST", []),
    ("Five leaders", "limited to 5 leaders per cohort", []), ("Six leaders", "limited to 5 leaders per cohort", ["Six"]), ("a six-week program", "A live 6-week program", []),
    ("in two plans", "x", []), ("a two month internship", "x", ["two"]), ("a 2-month internship", "A paid 2-month FDE internship", []),
    ("Week 4 runs from Feb 8 to Feb 12, 2027", "Week 4 Retrieval-Augmented Generation (RAG) Feb 8 – Feb 12, 2027", []),
    ("From 29 Dec to 3 Jan", "The hunt runs from 29 Dec to 3 Jan", []), ("3-5 January", "3 Jan to 5 Jan", []), ("the April 2027 batch", DATES, ["April"]),
    ("You may join in May 2027", DATES, ["May"]), ("You may join", DATES, []), ("Support is 24/7", "x", ["24", "7"]),
    ("WhatsApp +91 99490 14298", "x", []), ("WhatsApp +91 98765 43210", "x", ["91", "98765", "43210"]), ("1. Agents\n2. RAG", "x", []),
    ("20+ years", "His 20+ year career", []), ("5th Floor, Telangana 500084", "5th Floor, CS Coworking Spaces, Telangana 500084", []),
])
def test_every_figure_needs_a_quote_that_holds_it(said, quote, missing):
    assert [f.said for f in unquoted(said, [quote])] == missing


def test_a_price_is_one_figure():
    assert [(f.kind, int(f.value)) for f in facts("₹1,25,000 (₹1,05,932 + 18% GST)")] == [("price", 125000), ("price", 105932), ("percent", 18)]


def keep(answer, quotes, question="Tell me about the Accelerator"):
    return keep_quoted(answer, quotes, question, NOT_COVERED)


def test_only_the_claim_without_a_quote_is_dropped():
    kept = keep("The Standard plan costs ₹20,060 incl. GST. It starts on 18 Jan 2027. The next one is in June 2027.", [STANDARD, DATES], "What does it cost?")
    assert kept.text == "The Standard plan costs ₹20,060 incl. GST. It starts on 18 Jan 2027."
    assert kept.dropped == ["The next one is in June 2027."] and kept.missing == ["June"]


def test_a_list_loses_only_the_wrong_line():
    kept = keep("Our plans:\n- Standard: ₹20,060\n- Placement Support: ₹25,000", [STANDARD])
    assert kept.text == "Our plans:\n- Standard: ₹20,060"
    assert keep("You learn to build agents.\nOur plans:\n- Standard: ₹20,060", [DATES]).text == "You learn to build agents."


def test_a_sentence_that_leans_on_a_dropped_one_goes_too():
    assert keep("It costs ₹999. This includes everything. You build agents.", [DATES]).text == "You build agents."


@pytest.mark.parametrize("answer, question", [
    ("It costs ₹999.", "Tell me more"),  # nothing left
    ("The plan costs ₹999. You build agents every week.", "How much is it?"),  # what is left does not say how much
    ("The plan costs ₹999 and the knowledge base does not mention instalments. You build agents.", "Can I pay in parts?"),  # the gap would be hidden
])
def test_an_answer_that_lost_its_point_is_empty(answer, question):
    assert keep(answer, [DATES], question).text == ""


def test_repeating_the_users_figure_to_say_it_is_not_covered_is_no_claim():
    said = "Our next batch runs from 18 Jan to 26 Feb 2027. The knowledge base doesn't mention an April 2027 batch."
    assert keep(said, [DATES], "When is the April 2027 batch?").text == said
    assert keep(said, [DATES], "When is the next batch?").text == ""  # April is the model's own idea
    assert keep("Yes, it is ₹999 now.", [DATES], "It costs ₹999 now, right?").text == ""
