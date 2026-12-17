import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from devpulse.analysis.cloudflare import CLOUDFLARE_MODEL, CloudflareProvider
from devpulse.analysis.providers import (
    ProviderError,
    ProviderRateLimited,
    ProviderRejected,
    ProviderRequest,
    ProviderUnavailable,
)

ACCOUNT = "0123456789abcdef0123456789abcdef"
TOKEN = "cf-token-that-is-not-real"
REQUEST = ProviderRequest(
    system="be exact",
    user="analyse this",
    schema={"type": "object", "properties": {"answer": {"type": "integer"}}},
)
Handler = Callable[[httpx.Request], httpx.Response]


def completion(content: str = '{"answer":3}') -> dict[str, Any]:
    return {
        "success": True,
        "errors": [],
        "messages": [],
        "result": {
            "id": "chatcmpl-1",
            "object": "chat.completion",
            "model": "@cf/meta/llama-3.3-70b-json",
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": content},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 21, "completion_tokens": 5, "total_tokens": 26},
        },
    }


def provider_for(handler: Handler) -> CloudflareProvider:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return CloudflareProvider(ACCOUNT, TOKEN, client=client)


def test_a_completion_is_read() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=completion())

    reply = provider_for(handle).generate(REQUEST)
    assert reply.text == '{"answer":3}'
    assert reply.model == "@cf/meta/llama-3.3-70b-json"
    assert reply.input_tokens == 21
    assert reply.output_tokens == 5
    assert reply.fallback is False


def test_the_request_names_the_model_asks_for_the_schema_and_hides_the_token_in_a_header() -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=completion())

    provider_for(handle).generate(REQUEST)
    request = seen[0]
    assert request.url.path == f"/client/v4/accounts/{ACCOUNT}/ai/run/{CLOUDFLARE_MODEL}"
    assert request.headers["authorization"] == f"Bearer {TOKEN}"
    assert TOKEN not in str(request.url)
    body = json.loads(request.content)
    assert [message["role"] for message in body["messages"]] == ["system", "user"]
    assert body["response_format"] == {"type": "json_schema", "json_schema": REQUEST.schema}
    assert body["max_tokens"] == 2048


def test_the_older_response_layout_is_read_too() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"success": True, "errors": [], "result": {"response": {"answer": 3}}}
        )

    reply = provider_for(handle).generate(REQUEST)
    assert json.loads(reply.text) == {"answer": 3}
    assert reply.model == CLOUDFLARE_MODEL


@pytest.mark.parametrize(
    ("status", "kind"),
    [
        (429, ProviderRateLimited),
        (408, ProviderUnavailable),
        (500, ProviderUnavailable),
        (503, ProviderUnavailable),
        (400, ProviderRejected),
        (401, ProviderRejected),
        (403, ProviderRejected),
    ],
)
def test_a_refusal_becomes_the_matching_provider_error(
    status: int, kind: type[ProviderError]
) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"success": False, "errors": [{"message": "no"}]})

    with pytest.raises(kind) as caught:
        provider_for(handle).generate(REQUEST)
    assert str(status) in str(caught.value)


def test_a_rate_limit_keeps_the_retry_after_hint() -> None:
    def hinted(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"retry-after": "120"}, json={"errors": []})

    def unhinted(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"errors": []})

    with pytest.raises(ProviderRateLimited) as with_hint:
        provider_for(hinted).generate(REQUEST)
    with pytest.raises(ProviderRateLimited) as without_hint:
        provider_for(unhinted).generate(REQUEST)
    assert with_hint.value.retry_after_seconds == 120.0
    assert without_hint.value.retry_after_seconds is None


def test_an_error_message_never_holds_the_token_or_the_account_id() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        message = f"bad {TOKEN} for {ACCOUNT}"
        return httpx.Response(401, json={"success": False, "errors": [{"message": message}]})

    with pytest.raises(ProviderRejected) as caught:
        provider_for(handle).generate(REQUEST)
    assert TOKEN not in str(caught.value)
    assert ACCOUNT not in str(caught.value)
    assert "[token]" in str(caught.value)


def test_a_success_flag_that_is_false_is_unavailable() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"success": False, "errors": [{"code": 1}], "result": {}})

    with pytest.raises(ProviderUnavailable, match="reported a failure"):
        provider_for(handle).generate(REQUEST)


def test_a_body_that_is_not_json_is_unavailable() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="gateway page")

    with pytest.raises(ProviderUnavailable, match="not JSON"):
        provider_for(handle).generate(REQUEST)


def test_a_result_without_an_answer_is_unavailable() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"success": True, "errors": [], "result": {"x": 1}})

    with pytest.raises(ProviderUnavailable, match="unexpected"):
        provider_for(handle).generate(REQUEST)


def test_an_unreachable_cloudflare_is_unavailable() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route")

    with pytest.raises(ProviderUnavailable, match="could not reach Cloudflare"):
        provider_for(handle).generate(REQUEST)


@pytest.mark.parametrize(("account", "token"), [("", TOKEN), (ACCOUNT, "")])
def test_credentials_are_required(account: str, token: str) -> None:
    with pytest.raises(ValueError, match="required"):
        CloudflareProvider(account, token)
