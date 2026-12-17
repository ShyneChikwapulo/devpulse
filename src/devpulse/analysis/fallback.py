import logging
from dataclasses import replace

from devpulse.analysis.providers import (
    LLMProvider,
    ProviderError,
    ProviderRateLimited,
    ProviderRejected,
    ProviderReply,
    ProviderRequest,
    ProviderUnavailable,
)

logger = logging.getLogger("devpulse.analysis.fallback")

UNAVAILABLE_WAIT_SECONDS = 60.0
DEFAULT_WAIT_SECONDS = 900.0


def _wait(error: ProviderError) -> float:
    if isinstance(error, ProviderRateLimited):
        if error.retry_after_seconds is None:
            return DEFAULT_WAIT_SECONDS
        return error.retry_after_seconds
    return UNAVAILABLE_WAIT_SECONDS


class FallbackProvider:
    """Asks the primary provider, and the secondary one only when the primary is busy.

    A rate limit or an unavailable primary moves on to the secondary, and its reply is marked as
    a fallback so the analysis can hold the post for review. A rejection never falls back, because
    it points at a bug such as bad credentials. When both are busy the error with the shorter wait
    is raised, so a short blip of one is not stretched to the daily quota of the other.
    """

    def __init__(self, primary: LLMProvider, secondary: LLMProvider) -> None:
        self._primary = primary
        self._secondary = secondary

    @property
    def name(self) -> str:
        return f"{self._primary.name}+{self._secondary.name}"

    def generate(self, request: ProviderRequest) -> ProviderReply:
        try:
            return self._primary.generate(request)
        except ProviderRejected:
            raise
        except (ProviderRateLimited, ProviderUnavailable) as first:
            logger.warning(
                "%s could not answer (%s), trying %s",
                self._primary.name,
                first,
                self._secondary.name,
            )
            try:
                reply = self._secondary.generate(request)
            except ProviderRejected as rejected:
                logger.error(
                    "the fallback %s refused the request: %s", self._secondary.name, rejected
                )
                raise first from rejected
            except (ProviderRateLimited, ProviderUnavailable) as second:
                chosen, other = (second, first) if _wait(second) < _wait(first) else (first, second)
                raise chosen from other
            return replace(reply, fallback=True)
