import pytest

from app.chat import REFUSAL, Chat, Classification, KBAnswer
from app.evals import search_hit
from app.kb import load_sections
from app.llm.base import Overloaded, Usage
from app.llm.client import LLM
from app.llm.quota import Quota
from app.retrieval import DIMENSIONS, EMBEDDINGS, LONG, TOP, Retriever, load_embeddings, make_chunks, sync_chunks
from conftest import FakeProvider

SECTIONS = load_sections()
CHUNKS = {c.id: c for c in make_chunks(SECTIONS)}
VECTORS = load_embeddings(list(CHUNKS.values()))


def by_heading(section_id, heading):
    return next(c for c in CHUNKS.values() if c.section_id == section_id and heading in c.path)


class FakeEmbedder:
    """Points every question at one chunk by returning that chunk's own vector."""

    name, model = "gemini", "gemini-embedding-2"

    def __init__(self, result):
        self.result, self.asked = result, []

    async def embed(self, text):
        self.asked.append(text)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result, Usage(12, 0, 0)


def test_no_text_is_lost_or_repeated():
    for section in SECTIONS.values():
        parts = [c.text for c in CHUNKS.values() if c.section_id == section.id]
        assert "\n".join(parts) == section.text


def test_short_sections_stay_whole_and_long_ones_split_at_subheadings():
    for section in SECTIONS.values():
        parts = [c for c in CHUNKS.values() if c.section_id == section.id]
        assert (len(parts) > 1) == (len(section.text) > LONG), section.id


def test_tables_stay_whole():
    plans = by_heading("S3.1", "The two plans").text
    assert "Standard (₹20,060 incl. GST)" in plans and "Placement training and mock interviews\nNo\nYes" in plans
    curriculum = by_heading("S3.1", "Curriculum").text
    assert all(f"Week {n}" in curriculum for n in range(1, 7))
    assert "Ranks 1 and 2" in by_heading("S6", "Prizes").text and "Top 10\nInterview calls." in by_heading("S6", "Prizes").text


def test_each_chunk_carries_its_section_path():
    assert by_heading("S3.1", "The two plans").path == "Our programs and curriculum > AI FDE Accelerator > The two plans"
    assert by_heading("S5.4", "Capacitor").path.startswith("Projects and success stories > Capacitor label")


def test_the_saved_embeddings_match_the_chunks():
    assert VECTORS.keys() == CHUNKS.keys() and all(len(v) == DIMENSIONS for v in VECTORS.values())


def test_stale_embeddings_are_refused():
    first, *rest = CHUNKS.values()
    with pytest.raises(RuntimeError, match="embed_kb"):
        load_embeddings([first._replace(text="Changed"), *rest])


async def test_loading_the_chunks_twice_changes_nothing(pool):
    await sync_chunks(pool)
    await sync_chunks(pool)
    assert await pool.fetchval("select count(*) from kb_chunks") == len(CHUNKS)


async def test_an_old_index_is_replaced(pool):
    await pool.execute("update kb_chunks set version = 'old', content = 'old'")
    await sync_chunks(pool)
    assert await pool.fetchval("select count(*) from kb_chunks where content = 'old'") == 0


def retriever(pool, embedder):
    return Retriever(pool, LLM([], Quota(pool, {}), retry_delay=0, embedders=[embedder]))


async def test_meaning_finds_a_chunk_that_shares_no_words(pool):
    target = by_heading("S3.1", "An honest note")
    found = await retriever(pool, FakeEmbedder(VECTORS[target.id])).search("zzz")
    assert found.hits[0].id == target.id and target in found.chunks and found.by == "vectors and keywords"
    assert len(found.hits) == TOP
    first = found.hits[0]
    assert first.similarity == pytest.approx(1, abs=.001)  # its own vector
    assert [h.score for h in found.hits] == sorted((h.score for h in found.hits), reverse=True) and first.score > 0


async def test_keywords_find_an_exact_name(pool):
    unrelated = VECTORS[by_heading("S4.6", "Interview").id]
    found = await retriever(pool, FakeEmbedder(unrelated)).search("HighRadius")
    assert any("HighRadius" in c.text for c in found.chunks)


async def test_the_opening_of_a_split_section_comes_along(pool):
    target = by_heading("S3.1", "The two plans")
    found = await retriever(pool, FakeEmbedder(VECTORS[target.id])).search("zzz")
    opening = next(c for c in CHUNKS.values() if c.section_id == "S3.1")
    assert opening in found.chunks and len(found.chunks) == len({c.id for c in found.chunks})


async def test_when_embedding_fails_keywords_still_work_and_the_reason_is_kept(pool):
    found = await retriever(pool, FakeEmbedder(Overloaded("busy"))).search("Who won placement at Tradl?")
    assert found.by == "keywords only" and any(c.section_id == "S5.6" for c in found.chunks)
    switch = await pool.fetchrow("select stage, from_model, to_model, reason from provider_events")
    assert tuple(switch) == ("embed", "gemini-embedding-2", "keyword search", "overloaded")


async def test_embedding_a_question_is_counted_and_priced(pool):
    await retriever(pool, FakeEmbedder(VECTORS["S6"] if "S6" in VECTORS else next(iter(VECTORS.values())))).search("prizes")
    call = await pool.fetchrow("select stage, model, input_tokens, status, cost_usd::float as cost from llm_calls")
    assert (call["stage"], call["model"], call["input_tokens"], call["status"]) == ("embed", "gemini-embedding-2", 12, "ok")
    assert call["cost"] == pytest.approx(12 * 0.20 / 1e6)


async def test_a_question_with_only_odd_characters_does_not_break_the_search(pool):
    for text in ("???", "' | & ! :* <->", "one-on-one at 9:00 (IST)"):
        assert (await retriever(pool, FakeEmbedder(next(iter(VECTORS.values())))).search(text)).chunks


async def test_the_users_own_words_are_searched_too(pool):
    """The rewrite may spell out a short form that the knowledge base uses as it is."""
    unrelated = FakeEmbedder(VECTORS[by_heading("S4.6", "Interview").id])
    found = await retriever(pool, unrelated).search("When is Teaching Assistant support available?", said="When is TA support available?")
    assert any("TA support for doubts" in c.text for c in found.chunks)
    assert unrelated.asked == ["When is Teaching Assistant support available?"]


async def test_the_company_name_does_not_steer_the_search(pool):
    embedder = FakeEmbedder(VECTORS["S4.6"])
    a = await retriever(pool, embedder).search("When is the Alumnx AI Labs demo day?")
    b = await retriever(pool, embedder).search("When is the demo day?")
    assert embedder.asked == ["When is the demo day?"] * 2 and a.hits == b.hits
    assert any("Demo day is Saturday 27 Feb 2027" in c.text for c in a.chunks)


async def test_a_question_that_is_only_the_company_name_is_still_searched(pool):
    embedder = FakeEmbedder(VECTORS["S1#1"])
    assert (await retriever(pool, embedder).search("What is Alumnx AI Labs?")).chunks
    assert (await retriever(pool, embedder).search("Alumnx")).chunks and embedder.asked[-1] == "Alumnx"


KB = Classification(route="kb", category="programs_fees", search_query="price of the plan with placement support", use_resume=False)
PLANS = by_heading("S3.1", "The two plans")


async def ask(pool, answer, embedder=None):
    provider = FakeProvider(KB, answer)
    llm = LLM([provider], Quota(pool, {}), retry_delay=0, round_delay=0, embedders=[embedder or FakeEmbedder(VECTORS[PLANS.id])])
    return await Chat(llm, SECTIONS, Retriever(pool, llm)).reply("aur placement wala?", []), provider, llm


async def test_the_model_sees_only_the_chunks_that_were_found(pool):
    answer = KBAnswer(answerable=True, answer="₹25,000.", quotes=[{"text": "With Placement Support (₹25,000 incl. GST)", "section_id": "S3.1"}], main_question_answered=True)
    reply, provider, llm = await ask(pool, answer)
    prompt = provider.calls[1]["messages"][0]["content"]
    assert reply.kind == "answer" and PLANS.text in prompt
    assert "Mandava" not in prompt and len(prompt) < 14_000
    assert llm.embedders[0].asked == ["price of the plan with placement support"]  # the rewritten question, not "aur placement wala?"
    assert PLANS.id in [h["id"] for h in reply.trace["search"]["chunks"]]


async def test_a_real_quote_from_a_chunk_that_was_not_sent_is_blocked(pool):
    answer = KBAnswer(answerable=True, answer="In Kondapur.", quotes=[{"text": "5th Floor, CS Coworking Spaces, Whitefields, Kondapur", "section_id": "S1"}], main_question_answered=True)
    reply, provider, _ = await ask(pool, answer)
    assert "Coworking" not in provider.calls[1]["messages"][0]["content"]
    assert reply.content == REFUSAL and reply.trace["check"]["result"] == "blocked"


def test_a_search_hit_means_the_right_section_and_the_facts_came_back():
    question = {"sections": ["S3", "S3.1"], "must_include": ["25,000"]}
    trace = lambda *ids: {"search": {"chunks": [{"id": i} for i in ids]}}  # noqa: E731
    assert search_hit(question, trace(PLANS.id, "S6#1"), CHUNKS) == (True, True)
    assert search_hit(question, trace("S3.1#2"), CHUNKS) == (True, False)
    assert search_hit(question, trace("S6#1"), CHUNKS) == (False, False)
    assert search_hit({"sections": [], "must_include": []}, trace("S6#1"), CHUNKS) is None  # nothing to find
    assert search_hit(question, {"search": None}, CHUNKS) is None  # the whole knowledge base was sent


def test_the_embeddings_file_is_part_of_the_fingerprint():
    from app.evals import answer_files
    names = {f.name for f in answer_files()}
    assert {"retrieval.py", EMBEDDINGS.name} <= names
