"""Builds the parts of the app from settings."""
import asyncpg

from .config import Settings
from .llm.client import LLM
from .llm.gemini import Gemini
from .llm.groq import Groq
from .llm.quota import Quota, limits_from


def build_llm(settings: Settings, pool: asyncpg.Pool, fallback: bool = True) -> LLM:
    """Providers without a key are left out. With none, chat uses its no-model replies."""
    keys = {"gemini": (Gemini, settings.gemini_api_key), "groq": (Groq, settings.groq_api_key)}
    names = [settings.primary_provider] + ([settings.fallback_provider] if fallback else [])
    providers = [keys[n][0](keys[n][1]) for n in dict.fromkeys(names) if keys[n][1]]
    return LLM(providers, Quota(pool, limits_from(settings.model_limits)))
