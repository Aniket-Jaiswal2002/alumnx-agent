"""Builds the parts of the app from settings."""
import asyncpg

from .config import Settings
from .llm.client import LLM
from .llm.gemini import LAST_RESORT_MODEL, Gemini, GeminiEmbedder
from .llm.groq import Groq
from .llm.quota import Quota, limits_from
from .retrieval import DIMENSIONS


def build_llm(settings: Settings, pool: asyncpg.Pool, fallback: bool = True) -> LLM:
    """Providers without a key are left out. With none, chat uses its no-model replies.

    A second Gemini model comes last. It costs about six times as much per answer, but has its own limits.
    """
    keys = {"gemini": (Gemini, settings.gemini_api_key), "groq": (Groq, settings.groq_api_key)}
    names = [settings.primary_provider] + ([settings.fallback_provider] if fallback else [])
    providers = []
    for name in dict.fromkeys(names):
        make, key = keys[name]
        if key:
            providers.append(make(key))
    if fallback and settings.gemini_api_key and "gemini" in names:
        providers.append(Gemini(settings.gemini_api_key, model=LAST_RESORT_MODEL))
    embedder = GeminiEmbedder(settings.gemini_api_key, DIMENSIONS) if settings.gemini_api_key else None
    return LLM(providers, Quota(pool, limits_from(settings.model_limits)), embedder=embedder)
