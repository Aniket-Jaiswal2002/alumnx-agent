"""Builds the parts of the app from settings."""
import asyncpg

from .config import Settings
from .llm.client import LLM
from .llm.gemini import BACKUP_MODEL, Gemini
from .llm.groq import Groq
from .llm.quota import Quota, limits_from


def build_llm(settings: Settings, pool: asyncpg.Pool, fallback: bool = True) -> LLM:
    """Providers without a key are left out. With none, chat uses its no-model replies.

    Gemini brings a second, lighter model, because its models are overloaded separately.
    """
    keys = {"gemini": (Gemini, settings.gemini_api_key), "groq": (Groq, settings.groq_api_key)}
    names = [settings.primary_provider] + ([settings.fallback_provider] if fallback else [])
    providers = []
    for name in dict.fromkeys(names):
        make, key = keys[name]
        if key:
            providers.append(make(key))
            if name == "gemini" and fallback:
                providers.append(Gemini(key, model=BACKUP_MODEL))
    return LLM(providers, Quota(pool, limits_from(settings.model_limits)))
