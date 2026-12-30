import groq
from pydantic import BaseModel, ValidationError

from .base import MAX_OUTPUT_TOKENS, TIMEOUT_SECONDS, BadOutput, Completion, Overloaded, ProviderError, RateLimited, Usage

SMALL_STAGES = {"classify", "sentiment"}


class Groq:
    name = "groq"

    def __init__(self, api_key: str, base_url: str | None = None):
        self._client = groq.AsyncGroq(api_key=api_key, base_url=base_url, max_retries=0, timeout=TIMEOUT_SECONDS)

    def model_for(self, stage: str) -> str:
        return "openai/gpt-oss-20b" if stage in SMALL_STAGES else "openai/gpt-oss-120b"

    async def complete(self, model: str, messages: list[dict], schema: type[BaseModel]) -> Completion:
        try:
            raw = await self._client.chat.completions.with_raw_response.create(
                model=model,
                messages=messages,
                temperature=0,
                reasoning_effort="low",
                max_completion_tokens=MAX_OUTPUT_TOKENS,
                response_format={
                    "type": "json_schema",
                    "json_schema": {"name": schema.__name__, "strict": True, "schema": schema.model_json_schema()},
                },
            )
            reply = await raw.parse()
        except groq.RateLimitError as e:
            raise RateLimited(e.response.headers.get("retry-after")) from e
        except groq.APIStatusError as e:
            if e.status_code == 503:
                raise Overloaded("Groq is overloaded") from e
            # 413 means the prompt is larger than the per-minute token limit, so a retry cannot help.
            raise ProviderError(f"Groq returned {e.status_code}", retry=e.status_code >= 500) from e
        except groq.APIError as e:
            raise ProviderError(type(e).__name__, retry=not isinstance(e, groq.APITimeoutError)) from e

        u = reply.usage
        cached = u.prompt_tokens_details.cached_tokens if u.prompt_tokens_details else 0
        usage = Usage(u.prompt_tokens, cached or 0, u.completion_tokens)
        try:
            value = schema.model_validate_json(reply.choices[0].message.content or "")
        except ValidationError as e:
            raise BadOutput(usage) from e
        left = raw.headers.get("x-ratelimit-remaining-requests", "")
        return Completion(value, usage, int(left) if left.isdigit() else None)
