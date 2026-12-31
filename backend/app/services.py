"""Builds the parts of the app from settings."""
import asyncpg

from .config import Settings
from .llm.budget import Budget
from .llm.client import LLM
from .llm.gemini import Gemini, GeminiEmbedder
from .llm.groq import Groq
from .llm.quota import ALUMNX, Quota, limits_from
from .retrieval import DIMENSIONS

ALUMNX_URL = "https://fde-talent-hunt-geminikeys.onrender.com"


def build_llm(settings: Settings, pool: asyncpg.Pool, fallback: bool = True) -> LLM:
    """The organiser's Gemini key does everything. Groq's free tier takes over if it fails or its budget is used.

    Keys that are not set are left out. With none, chat uses its no-model replies. Groq has no embeddings, so without
    the organiser's key the search goes by keywords. Without fallback, only the first key is used: evals measure one model.
    """
    key, providers, embedders = settings.gemini_fde_talent_hunt_key, [], []
    if key:
        providers.append(Gemini(key, ALUMNX_URL, name=ALUMNX))
        embedders.append(GeminiEmbedder(key, DIMENSIONS, ALUMNX_URL, name=ALUMNX))
    if settings.groq_api_key:
        providers.append(Groq(settings.groq_api_key))
    quota, budget = Quota(pool, limits_from(settings.model_limits)), Budget(pool, ALUMNX_URL, key) if key else None
    if not fallback:  # nothing to switch to, so a model that timed out is asked again at once
        return LLM(providers[:1], quota, embedders=embedders, budget=budget, pause_seconds=0)
    return LLM(providers, quota, embedders=embedders, budget=budget)
