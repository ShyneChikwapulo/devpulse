import re

import httpx

from devpulse.analysis.providers import (
    ProviderError,
    ProviderRateLimited,
    ProviderRejected,
    ProviderReply,
    ProviderRequest,
    ProviderUnavailable,
)

DEFAULT_MODEL = "gemini-3.5-flash"
DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_TIMEOUT_SECONDS = 90.0
MAX_MESSAGE_CHARS = 300
MAX_READ_CHARS = 2000


_RETRY_IN = re.compile(r"retry in (?:(\d+)h)?(?:(\d+)m)?(?:(\d+(?:\.\d+)?)s)?", re.IGNORECASE)


def _int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _error_message(response: httpx.Response) -> str:
    """Read the message from either error shape Google uses, or fall back to the raw text."""
    try:
        body = response.json()
    except ValueError:
        return response.text[:MAX_READ_CHARS]
    message: object = None
    if isinstance(body, dict):
        error = body.get("error")
        message = error.get("message") if isinstance(error, dict) else body.get("message")
    if isinstance(message, str) and message:
        return message[:MAX_READ_CHARS]
    return response.text[:MAX_READ_CHARS]


def _retry_after(response: httpx.Response, message: str) -> float | None:
    """Read how long to wait from the Retry-After header, or else from the message text.

    A daily quota arrives as a 429 whose message says, for example, retry in 21h9m5s.
    """
    value = response.headers.get("retry-after", "").strip()
    if value.isdigit():
        return float(value)
    match = _RETRY_IN.search(message)
    if match is None or not any(match.groups()):
        return None
    hours, minutes, seconds = match.groups()
    return int(hours or 0) * 3600 + int(minutes or 0) * 60 + float(seconds or 0)


def _error_for(response: httpx.Response, secret: str) -> ProviderError:
    status = response.status_code
    detail = _error_message(response).replace(secret, "[key]")[:MAX_MESSAGE_CHARS]
    message = f"Gemini returned {status}: {detail}"
    if status == 429:
        return ProviderRateLimited(message, _retry_after(response, message))
    if status == 408 or status >= 500:
        return ProviderUnavailable(message)
    return ProviderRejected(message)


class GeminiProvider:
    """Gemini through the Interactions API, with request storage switched off.

    Plain HTTP on purpose: the official client retries on its own, which would hide failures
    from the job queue that already retries, postpones and records them. The key travels in a
    header only, and is removed from any error message. The answer is the text of the
    model_output steps. Token counts are the input tokens and the output plus thinking tokens,
    because thinking counts against quotas.
    """

    name = "gemini"

    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_MODEL,
        *,
        client: httpx.Client | None = None,
        base_url: str = DEFAULT_BASE_URL,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        if not api_key:
            raise ValueError("a Gemini API key is required")
        self._api_key = api_key
        self._model = model
        self._url = f"{base_url.rstrip('/')}/interactions"
        self._client = client or httpx.Client(timeout=timeout_seconds)

    def generate(self, request: ProviderRequest) -> ProviderReply:
        body = {
            "model": self._model,
            "system_instruction": request.system,
            "input": request.user,
            "store": False,
            "response_format": {
                "type": "text",
                "mime_type": "application/json",
                "schema": request.schema,
            },
        }
        headers = {"x-goog-api-key": self._api_key, "Content-Type": "application/json"}
        try:
            response = self._client.post(self._url, headers=headers, json=body)
        except httpx.TransportError as error:
            raise ProviderUnavailable(f"could not reach Gemini: {type(error).__name__}") from error
        if response.status_code != 200:
            raise _error_for(response, self._api_key)
        return self._reply(response)

    def _reply(self, response: httpx.Response) -> ProviderReply:
        try:
            data = response.json()
        except ValueError as error:
            raise ProviderUnavailable("Gemini returned a response that is not JSON") from error
        if not isinstance(data, dict):
            raise ProviderUnavailable("Gemini returned an unexpected response")
        status = data.get("status")
        if status != "completed":
            raise ProviderUnavailable(f"the interaction ended with status {status!r}")
        parts: list[str] = []
        steps = data.get("steps")
        for step in steps if isinstance(steps, list) else []:
            if not isinstance(step, dict) or step.get("type") != "model_output":
                continue
            content = step.get("content")
            for part in content if isinstance(content, list) else []:
                if isinstance(part, dict) and isinstance(part.get("text"), str):
                    parts.append(part["text"])
        input_tokens: int | None = None
        output_tokens: int | None = None
        usage = data.get("usage")
        if isinstance(usage, dict):
            input_tokens = _int(usage.get("total_input_tokens"))
            answered = _int(usage.get("total_output_tokens"))
            thought = _int(usage.get("total_thought_tokens"))
            if answered is not None or thought is not None:
                output_tokens = (answered or 0) + (thought or 0)
        reported = data.get("model")
        return ProviderReply(
            text="".join(parts),
            model=reported if isinstance(reported, str) and reported else self._model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )
