from typing import NamedTuple, Protocol

from pydantic import BaseModel, ConfigDict

MAX_OUTPUT_TOKENS = 900
TIMEOUT_SECONDS = 25  # per network read, inside the SDKs. The client also limits each whole call.


class Out(BaseModel):
    """Base for model outputs. Strict schemas need every field required and nothing extra."""

    model_config = ConfigDict(extra="forbid")


class Usage(NamedTuple):
    input_tokens: int = 0  # includes cached_tokens
    cached_tokens: int = 0
    output_tokens: int = 0


class Completion(NamedTuple):
    value: BaseModel
    usage: Usage
    remaining_requests: int | None = None


class RateLimited(Exception):
    def __init__(self, retry_after: float | str | None = None):
        super().__init__(f"Rate limited, retry after {retry_after}")
        try:
            self.retry_after = float(retry_after)
        except (TypeError, ValueError):  # missing, or a date
            self.retry_after = None


class ProviderError(Exception):
    def __init__(self, message: str, retry: bool = True):
        super().__init__(message)
        self.retry = retry


class Overloaded(ProviderError):
    """The model is too busy right now. Another model is a better bet than an immediate retry."""


class BudgetUsed(Exception):
    """The key has spent its monthly budget."""


class BadOutput(Exception):
    """The model replied, and was paid for, but the reply doesn't match the schema."""

    def __init__(self, usage: Usage):
        super().__init__("Model output did not match the schema")
        self.usage = usage


class LLMUnavailable(Exception):
    pass


class Provider(Protocol):
    name: str

    def model_for(self, stage: str) -> str: ...

    async def complete(self, model: str, messages: list[dict], schema: type[BaseModel]) -> Completion: ...
