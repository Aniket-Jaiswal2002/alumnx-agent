import httpx
from google import genai
from google.genai import _interactions_errors as errors
from google.genai import types
from pydantic import BaseModel, ValidationError

from .base import MAX_OUTPUT_TOKENS, TIMEOUT_SECONDS, BadOutput, Completion, Overloaded, ProviderError, RateLimited, Usage

MODEL, LAST_RESORT_MODEL = "gemini-3.1-flash-lite", "gemini-helium"
STEP = {"user": "user_input", "assistant": "model_output"}


class Gemini:
    name = "gemini"

    def __init__(self, api_key: str, base_url: str | None = None, model: str = MODEL):
        self._model = model
        options = types.HttpOptions(
            base_url=base_url, timeout=TIMEOUT_SECONDS * 1000, retry_options=types.HttpRetryOptions(attempts=1)
        )
        self._client = genai.Client(api_key=api_key, http_options=options)

    def model_for(self, stage: str) -> str:
        return self._model

    async def complete(self, model: str, messages: list[dict], schema: type[BaseModel]) -> Completion:
        try:
            reply = await self._client.aio.interactions.create(
                model=model,
                store=False,  # never keep chats or resume text on Google's side
                system_instruction="\n\n".join(m["content"] for m in messages if m["role"] == "system"),
                input=[
                    {"type": STEP[m["role"]], "content": [{"type": "text", "text": m["content"]}]}
                    for m in messages
                    if m["role"] != "system"
                ],
                generation_config={"thinking_level": "low", "max_output_tokens": MAX_OUTPUT_TOKENS * 2},
                response_format={
                    "type": "text",
                    "mime_type": "application/json",
                    "schema": schema.model_json_schema(),
                },
            )
        except errors.RateLimitError as e:
            raise RateLimited(e.response.headers.get("retry-after")) from e
        except errors.APIStatusError as e:
            if e.status_code == 503:
                raise Overloaded("Gemini is overloaded") from e
            raise ProviderError(f"Gemini returned {e.status_code}", retry=e.status_code >= 500) from e
        except (errors.APITimeoutError, httpx.TimeoutException) as e:
            raise ProviderError("Gemini timed out", retry=False) from e
        except (errors.APIError, httpx.HTTPError) as e:
            raise ProviderError(type(e).__name__) from e

        u = reply.usage
        usage = Usage(
            u.total_input_tokens or 0,
            u.total_cached_tokens or 0,
            (u.total_output_tokens or 0) + (u.total_thought_tokens or 0),
        )
        try:
            value = schema.model_validate_json(reply.output_text or "")
        except ValidationError as e:
            raise BadOutput(usage) from e
        return Completion(value, usage)
