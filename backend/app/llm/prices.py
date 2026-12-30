from decimal import Decimal

from .base import Usage

# USD per 1M tokens: input, cached input, output. Checked on the providers' pricing pages on 30 Dec 2026.
PRICES = {
    "openai/gpt-oss-120b": (Decimal("0.33"), Decimal("0.165"), Decimal("0.71")),
    "openai/gpt-oss-20b": (Decimal("0.17"), Decimal("0.085"), Decimal("0.36")),
    "gemini-helium": (Decimal("1.50"), Decimal("0.075"), Decimal("7.50")),
    "gemini-embedding-2": (Decimal("0.20"), Decimal("0.20"), Decimal("0")),
    "gemini-3.1-flash-lite": (Decimal("0.25"), Decimal("0.025"), Decimal("1.50")),
}


def cost_usd(model: str, usage: Usage) -> Decimal:
    fresh, cached, output = PRICES[model]
    total = (
        (usage.input_tokens - usage.cached_tokens) * fresh + usage.cached_tokens * cached + usage.output_tokens * output
    )
    return total / 1_000_000
