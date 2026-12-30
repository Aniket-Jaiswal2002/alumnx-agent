import pytest

from app.kb import KB_PATH, check_citation, closest_section, kb_prompt, load_sections


@pytest.fixture(scope="module")
def sections():
    return load_sections(KB_PATH)


def test_sections(sections):
    assert len(sections) == 23
    assert sections["S3.1"].title == "AI FDE Accelerator"
    assert "₹20,060" in sections["S3"].text
    assert "29 Dec 2026" in sections["S6"].text


def test_every_word_of_the_kb_after_the_cover_page_is_in_a_section(sections):
    raw = KB_PATH.read_text(encoding="utf-8-sig")
    body = raw[raw.index("Alumnx AI Labs is a Hyderabad-based"):].split()
    kept = " ".join(s.title + " " + s.text for s in sections.values()).split()
    assert set(body) - set(kept) <= {f"{i}." for i in range(1, 7)} | {f"{a}.{b}" for a in range(1, 7) for b in range(1, 9)}


def test_prompt_labels_sections(sections):
    assert "[S3.1] AI FDE Accelerator\n" in kb_prompt(sections)


@pytest.mark.parametrize(
    "ids, quote, expected",
    [
        (["S3.2"], "limited to 5 leaders per cohort", ["S3.2"]),
        (["S3.2", "S9.9"], "limited to 5 leaders per cohort", ["S3.2"]),
        (["S9.9"], "limited to 5 leaders per cohort", []),
        (["S3.2"], "10 leaders per cohort", []),
        (["S3.2"], "", []),
        (["S3.2"], "leaders", []),
        (["S3.2"], "Limited  to 5\nleaders per cohort", ["S3.2"]),
        (["S1"], "limited to 5 leaders per cohort", []),
        (["S3"], "limited to 5 leaders per cohort", ["S3.2"]),  # cited the parent of the right section
    ],
)
def test_citation(sections, ids, quote, expected):
    assert check_citation(sections, ids, quote) == expected


def test_citation_ignores_curly_quotes_and_dashes(sections):
    assert check_citation(sections, ["S3.1"], "the day's core AI topic") == ["S3.1"]


@pytest.mark.parametrize(
    "question, expected",
    [
        ("Who is Vijender Pochampally and what is his background?", "S2"),
        ("Tell me about the personalised mentorship for senior professionals", "S3.2"),
        ("How should I prepare for interviews? interview preparation tips", "S4.6"),
        ("Who teaches the programs?", "S2"),
        ("What does the AI FDE Accelerator cost?", "S3"),
        ("When does the talent hunt start?", "S6"),
        ("What is the weather in Paris?", None),
    ],
)
def test_closest_section(sections, question, expected):
    found = closest_section(sections, question)
    assert (found.id if found else None) == expected
