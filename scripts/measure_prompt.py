"""Send one real knowledge base question to each configured provider twice, and print tokens, cost and time.

Run from the project folder: .venv/Scripts/python scripts/measure_prompt.py
Costs about $0.02 on Gemini.
"""
import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.chat import ANSWER_RULES, KBAnswer  # noqa: E402
from app.config import Settings  # noqa: E402
from app.kb import check_citation, kb_prompt, load_sections  # noqa: E402
from app.llm.gemini import Gemini  # noqa: E402
from app.llm.groq import Groq  # noqa: E402
from app.llm.prices import cost_usd  # noqa: E402


async def main() -> None:
    settings, sections = Settings(), load_sections()
    messages = [
        {"role": "system", "content": ANSWER_RULES + kb_prompt(sections)},
        {"role": "user", "content": "What does the Accelerator with Placement Support cost?"},
    ]
    for make, key in ((Gemini, settings.gemini_api_key), (Groq, settings.groq_api_key)):
        if not key:
            print(f"{make.name}: no key set, skipped")
            continue
        provider = make(key)
        model = provider.model_for("answer")
        for attempt in (1, 2):
            started = time.monotonic()
            try:
                done = await provider.complete(model, messages, KBAnswer)
            except Exception as e:
                print(f"{model} #{attempt}: {type(e).__name__}: {e}")
                break
            cost, cited = cost_usd(model, done.usage), check_citation(sections, done.value.section_ids, done.value.quote)
            print(f"{model} #{attempt}: {done.usage} ${cost:.5f} {time.monotonic() - started:.1f}s")
            print(f"  {done.value.answer}\n  cited {cited}; $5 buys about {5 / float(cost):.0f} answers like this")


asyncio.run(main())
