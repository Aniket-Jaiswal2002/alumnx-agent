"""Builds the parts of the app from settings."""
import asyncpg

from .config import Settings
from .llm.budget import Budget
from .llm.client import LLM
from .llm.gemini import LAST_RESORT_MODEL, Gemini, GeminiEmbedder
from .llm.groq import Groq
from .llm.quota import ALUMNX, Quota, limits_from
from .retrieval import DIMENSIONS

ALUMNX_URL = "https://fde-talent-hunt-geminikeys.onrender.com"
OWN_GEMINI_URL = None  # Google itself


def build_llm(settings: Settings, pool: asyncpg.Pool, fallback: bool = True, private: bool = False) -> LLM:
    """Order: the organiser's key, our own Gemini key, Groq, then a dearer Gemini model on our own key.

    Keys that are not set are left out. With none, chat uses its no-model replies. The LLM skips the organiser's key
    for anything personal. Without fallback, only the first key is used: evals measure one model.
    private leaves the organiser's key out completely, for the job test.
    """
    shared, own = "" if private else settings.gemini_fde_talent_hunt_key, settings.gemini_api_key
    providers, embedders = [], []
    if shared:
        providers.append(Gemini(shared, ALUMNX_URL, name=ALUMNX))
        embedders.append(GeminiEmbedder(shared, DIMENSIONS, ALUMNX_URL, name=ALUMNX))
    names = dict.fromkeys([settings.primary_provider, settings.fallback_provider])
    for name in names:
        if name == "gemini" and own:
            providers.append(Gemini(own, OWN_GEMINI_URL))
        if name == "groq" and settings.groq_api_key:
            providers.append(Groq(settings.groq_api_key))
    if own and "gemini" in names:
        providers.append(Gemini(own, OWN_GEMINI_URL, model=LAST_RESORT_MODEL))
    if own:
        embedders.append(GeminiEmbedder(own, DIMENSIONS, OWN_GEMINI_URL))
    quota, budget = Quota(pool, limits_from(settings.model_limits)), Budget(pool, ALUMNX_URL, shared) if shared else None
    if not fallback:  # nothing to switch to, so a model that timed out is asked again at once
        return LLM(providers[:1], quota, embedders=embedders[:1], budget=budget, pause_seconds=0)
    return LLM(providers, quota, embedders=embedders, budget=budget)
