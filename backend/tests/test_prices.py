from decimal import Decimal

from app.llm.base import Usage
from app.llm.prices import cost_usd


def test_cached_tokens_are_part_of_input_and_cheaper():
    assert cost_usd("openai/gpt-oss-120b", Usage(8000, 7000, 200)) == Decimal("0.001627")


def test_gemini_price():
    assert cost_usd("gemini-helium", Usage(7000, 0, 300)) == Decimal("0.01275")
    assert cost_usd("gemini-3.1-flash-lite", Usage(7000, 0, 300)) == Decimal("0.0022")
