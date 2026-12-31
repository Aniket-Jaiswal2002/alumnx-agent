from google import genai
from google.genai import errors, types
from pydantic import BaseModel, ValidationError

from .base import MAX_OUTPUT_TOKENS, TIMEOUT_SECONDS, BadOutput, BudgetUsed, Completion, Overloaded, ProviderError, RateLimited, Usage

EMBEDDING_MODEL = "gemini-embedding-2"
MODEL, LAST_RESORT_MODEL = "gemini-3.1-flash-lite", "gemini-helium"
ROLE = {"user": "user", "assistant": "model"}


def _client(api_key: str, base_url: str | None) -> genai.Client:
    return genai.Client(api_key=api_key, http_options=types.HttpOptions(
        base_url=base_url, timeout=TIMEOUT_SECONDS * 1000, retry_options=types.HttpRetryOptions(attempts=1)
    ))


def _translate(e: Exception) -> Exception:
    if "Timeout" in type(e).__name__:  # from httpx or httpx2: the SDK uses whichever is installed
        return ProviderError("Gemini timed out", retry=False)
    if not isinstance(e, errors.APIError):
        return ProviderError(type(e).__name__)
    if e.code == 429:
        if "budget" in str(e.message).lower():  # the organiser's proxy
            return BudgetUsed()
        return RateLimited(e.response.headers.get("retry-after") if e.response is not None else None)
    if e.code in (502, 503):  # the proxy says 502 when Google is busy
        return Overloaded("Gemini is overloaded")
    return ProviderError(f"Gemini returned {e.code}", retry=e.code >= 500)


class Gemini:
    """Plain generate_content, the only call the organiser's proxy supports. Nothing is stored for later turns."""

    def __init__(self, api_key: str, base_url: str | None = None, model: str = MODEL, name: str = "gemini"):
        self.name, self._model, self._client = name, model, _client(api_key, base_url)

    def model_for(self, stage: str) -> str:
        return self._model

    async def complete(self, model: str, messages: list[dict], schema: type[BaseModel]) -> Completion:
        try:
            reply = await self._client.aio.models.generate_content(
                model=model,
                contents=[
                    types.Content(role=ROLE[m["role"]], parts=[types.Part(text=m["content"])])
                    for m in messages if m["role"] != "system"
                ],
                config=types.GenerateContentConfig(
                    system_instruction="\n\n".join(m["content"] for m in messages if m["role"] == "system") or None,
                    thinking_config=types.ThinkingConfig(thinking_level="low"),
                    temperature=0,
                    max_output_tokens=MAX_OUTPUT_TOKENS * 2,
                    response_mime_type="application/json",
                    response_json_schema=schema.model_json_schema(),
                ),
            )
        except Exception as e:
            raise _translate(e) from e

        u = reply.usage_metadata or types.GenerateContentResponseUsageMetadata()
        usage = Usage(
            u.prompt_token_count or 0,
            u.cached_content_token_count or 0,
            (u.candidates_token_count or 0) + (u.thoughts_token_count or 0),
        )
        try:
            value = schema.model_validate_json(reply.text or "")
        except ValidationError as e:
            raise BadOutput(usage) from e
        return Completion(value, usage)


class GeminiEmbedder:
    model = EMBEDDING_MODEL

    def __init__(self, api_key: str, dimensions: int, base_url: str | None = None, name: str = "gemini"):
        self.name, self._client = name, _client(api_key, base_url)
        self._config = types.EmbedContentConfig(output_dimensionality=dimensions)

    async def embed(self, question: str) -> tuple[list[float], Usage]:
        return await self.embed_text(f"task: question answering | query: {question}")

    async def embed_text(self, text: str) -> tuple[list[float], Usage]:
        try:
            reply = await self._client.aio.models.embed_content(model=self.model, contents=text, config=self._config)
        except Exception as e:
            raise _translate(e) from e
        counted = reply.usage_metadata.prompt_token_count if reply.usage_metadata else None
        return reply.embeddings[0].values, Usage(counted or len(text) // 4)
