import json
import logging
from typing import Any

import httpx

from devpulse.analysis.providers import (
    ProviderError,
    ProviderRateLimited,
    ProviderRejected,
    ProviderReply,
    ProviderRequest,
    ProviderUnavailable,
)

logger = logging.getLogger("devpulse.analysis.cloudflare")

CLOUDFLARE_MODEL = "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
DEFAULT_BASE_URL = "https://api.cloudflare.com/client/v4"
DEFAULT_TIMEOUT_SECONDS = 120.0
MAX_OUTPUT_TOKENS = 2048
MAX_MESSAGE_CHARS = 300
MAX_READ_CHARS = 2000


def _int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _error_text(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return response.text[:MAX_READ_CHARS]
    if isinstance(body, dict):
        errors = body.get("errors")
        if isinstance(errors, list) and errors and isinstance(errors[0], dict):
            message = errors[0].get("message")
            if isinstance(message, str) and message:
                return message[:MAX_READ_CHARS]
    return response.text[:MAX_READ_CHARS]


def _answer(result: dict[str, Any]) -> str | None:
    """The text of the answer, in the chat layout or in the older response layout."""
    choices = result.get("choices")
    if isinstance(choices, list) and choices and isinstance(choices[0], dict):
        message = choices[0].get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if isinstance(content, str):
            return content
    answer = result.get("response")
    if isinstance(answer, str):
        return answer
    if isinstance(answer, dict | list):
        return json.dumps(answer)
    return None


class CloudflareProvider:
    """Workers AI over plain HTTP, asked for JSON that follows the schema.

    Plain HTTP on purpose, like the Gemini provider: failures must reach the job queue. The token
    travels in a header only, and the token and the account id are removed from any error message.
    A busy or unreachable Cloudflare is unavailable, a 429 is a rate limit, any other refusal is
    a rejection.
    """

    name = "cloudflare"

    def __init__(
        self,
        account_id: str,
        api_token: str,
        model: str = CLOUDFLARE_MODEL,
        *,
        client: httpx.Client | None = None,
        base_url: str = DEFAULT_BASE_URL,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        if not account_id or not api_token:
            raise ValueError("a Cloudflare account id and API token are required")
        self._account_id = account_id
        self._token = api_token
        self._model = model
        self._url = f"{base_url.rstrip('/')}/accounts/{account_id}/ai/run/{model}"
        self._client = client or httpx.Client(timeout=timeout_seconds)

    def generate(self, request: ProviderRequest) -> ProviderReply:
        body = {
            "messages": [
                {"role": "system", "content": request.system},
                {"role": "user", "content": request.user},
            ],
            "response_format": {"type": "json_schema", "json_schema": request.schema},
            "max_tokens": MAX_OUTPUT_TOKENS,
        }
        headers = {"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"}
        try:
            response = self._client.post(self._url, headers=headers, json=body)
        except httpx.TransportError as error:
            name = type(error).__name__
            raise ProviderUnavailable(f"could not reach Cloudflare: {name}") from error
        if response.status_code != 200:
            raise self._error_for(response)
        neurons = response.headers.get("cf-ai-neurons")
        if neurons:
            logger.info("Cloudflare used %s neurons", neurons)
        return self._reply(response)

    def _hide(self, text: str) -> str:
        return text.replace(self._token, "[token]").replace(self._account_id, "[account]")

    def _error_for(self, response: httpx.Response) -> ProviderError:
        status = response.status_code
        message = self._hide(f"Cloudflare returned {status}: {_error_text(response)}")
        message = message[:MAX_MESSAGE_CHARS]
        if status == 429:
            hint = response.headers.get("retry-after", "").strip()
            return ProviderRateLimited(message, float(hint) if hint.isdigit() else None)
        if status == 408 or status >= 500:
            return ProviderUnavailable(message)
        return ProviderRejected(message)

    def _reply(self, response: httpx.Response) -> ProviderReply:
        try:
            data = response.json()
        except ValueError as error:
            raise ProviderUnavailable("Cloudflare returned a response that is not JSON") from error
        if not isinstance(data, dict):
            raise ProviderUnavailable("Cloudflare returned an unexpected response")
        if data.get("success") is not True:
            raise ProviderUnavailable(
                self._hide(f"Cloudflare reported a failure: {json.dumps(data.get('errors'))}")[
                    :MAX_MESSAGE_CHARS
                ]
            )
        result = data.get("result")
        text = _answer(result) if isinstance(result, dict) else None
        if text is None or not isinstance(result, dict):
            raise ProviderUnavailable("Cloudflare returned an unexpected response")
        usage = result.get("usage")
        input_tokens = _int(usage.get("prompt_tokens")) if isinstance(usage, dict) else None
        output_tokens = _int(usage.get("completion_tokens")) if isinstance(usage, dict) else None
        reported = result.get("model")
        return ProviderReply(
            text=text,
            model=reported if isinstance(reported, str) and reported else self._model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )
