from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class ProviderRequest:
    system: str
    user: str
    schema: dict[str, Any]


@dataclass(frozen=True)
class ProviderReply:
    text: str
    model: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    fallback: bool = False


class ProviderError(Exception):
    """Base class for everything a provider can go wrong with."""


class ProviderRateLimited(ProviderError):
    """The provider refused for now. The same request can work later."""

    def __init__(self, message: str, retry_after_seconds: float | None = None) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class ProviderUnavailable(ProviderError):
    """The provider could not be reached or failed on its side. Worth retrying with backoff."""

    transient = True


class ProviderRejected(ProviderError):
    """The provider refused this request for good, for example bad credentials."""


class LLMProvider(Protocol):
    @property
    def name(self) -> str: ...

    def generate(self, request: ProviderRequest) -> ProviderReply:
        """Answer a request with JSON that follows request.schema, or raise a ProviderError."""
        ...
