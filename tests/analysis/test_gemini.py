import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from devpulse.analysis.gemini import GeminiProvider
from devpulse.analysis.providers import (
    ProviderError,
    ProviderRateLimited,
    ProviderRejected,
    ProviderRequest,
    ProviderUnavailable,
)

KEY = "test-key-that-is-not-real"
REQUEST = ProviderRequest(
    system="be exact",
    user="analyse this",
    schema={"type": "object", "properties": {"answer": {"type": "integer"}}},
)
Handler = Callable[[httpx.Request], httpx.Response]


def completed(**changes: Any) -> dict[str, Any]:
    """The shape of a real completed interaction, from a probe on 2026-12-08."""
    data: dict[str, Any] = {
        "status": "completed",
        "usage": {
            "total_tokens": 203,
            "total_input_tokens": 21,
            "total_cached_tokens": 0,
            "total_output_tokens": 5,
            "total_tool_use_tokens": 0,
            "total_thought_tokens": 177,
        },
        "steps": [
            {"signature": "opaque", "type": "thought"},
            {"content": [{"text": '{"answer":3}', "type": "text"}], "type": "model_output"},
        ],
        "object": "interaction",
        "model": "gemini-3.6-flash",
    }
    data.update(changes)
    return data


def provider_for(handler: Handler, model: str = "gemini-3.5-flash") -> GeminiProvider:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return GeminiProvider(KEY, model, client=client)


def respond(
    status: int = 200,
    body: dict[str, Any] | None = None,
    *,
    text: str | None = None,
    headers: dict[str, str] | None = None,
) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        if text is not None:
            return httpx.Response(status, text=text, headers=headers)
        return httpx.Response(status, json=body, headers=headers)

    return handler


def test_the_request_asks_for_json_without_storing_and_keeps_the_key_in_a_header() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=completed())

    provider_for(handler).generate(REQUEST)
    (request,) = seen
    assert request.method == "POST"
    assert request.url.path == "/v1beta/interactions"
    assert request.headers["x-goog-api-key"] == KEY
    assert KEY not in str(request.url)
    assert json.loads(request.content) == {
        "model": "gemini-3.5-flash",
        "system_instruction": "be exact",
        "input": "analyse this",
        "store": False,
        "response_format": {
            "type": "text",
            "mime_type": "application/json",
            "schema": REQUEST.schema,
        },
    }


def test_the_reply_carries_the_text_the_reported_model_and_both_token_counts() -> None:
    reply = provider_for(respond(body=completed())).generate(REQUEST)
    assert reply.text == '{"answer":3}'
    assert reply.model == "gemini-3.6-flash"
    assert reply.input_tokens == 21
    assert reply.output_tokens == 182


def test_the_provider_is_called_gemini() -> None:
    assert provider_for(respond(body=completed())).name == "gemini"


def test_several_text_parts_are_joined_and_other_steps_are_ignored() -> None:
    steps = [
        {"type": "thought", "signature": "x"},
        {"type": "model_output", "content": [{"type": "text", "text": '{"a":'}]},
        {"type": "model_output", "content": [{"type": "text", "text": "1}"}, {"type": "image"}]},
    ]
    reply = provider_for(respond(body=completed(steps=steps))).generate(REQUEST)
    assert reply.text == '{"a":1}'


def test_a_completed_interaction_without_text_gives_an_empty_reply() -> None:
    reply = provider_for(respond(body=completed(steps=[]))).generate(REQUEST)
    assert reply.text == ""


def test_missing_usage_and_model_are_tolerated() -> None:
    data = completed()
    del data["usage"]
    del data["model"]
    reply = provider_for(respond(body=data), model="gemini-x").generate(REQUEST)
    assert (reply.input_tokens, reply.output_tokens, reply.model) == (None, None, "gemini-x")


def test_an_interaction_that_did_not_complete_is_unavailable() -> None:
    with pytest.raises(ProviderUnavailable, match="status 'failed'"):
        provider_for(respond(body=completed(status="failed"))).generate(REQUEST)


@pytest.mark.parametrize(
    ("status", "body", "kind", "fragment"),
    [
        (
            503,
            {"message": "gemini-3.8-flash has high demand", "code": "service_unavailable"},
            ProviderUnavailable,
            "high demand",
        ),
        (
            503,
            {"error": {"code": 503, "message": "high demand", "status": "UNAVAILABLE"}},
            ProviderUnavailable,
            "high demand",
        ),
        (500, {"error": {"message": "internal"}}, ProviderUnavailable, "internal"),
        (502, {"message": "bad gateway"}, ProviderUnavailable, "bad gateway"),
        (504, {"message": "deadline"}, ProviderUnavailable, "deadline"),
        (408, {"message": "timeout"}, ProviderUnavailable, "timeout"),
        (
            429,
            {"error": {"message": "quota exceeded", "status": "RESOURCE_EXHAUSTED"}},
            ProviderRateLimited,
            "quota exceeded",
        ),
        (400, {"error": {"message": "bad schema"}}, ProviderRejected, "400: bad schema"),
        (401, {"error": {"message": "no key"}}, ProviderRejected, "401"),
        (403, {"error": {"message": "denied"}}, ProviderRejected, "403"),
        (404, {"error": {"message": "no such model"}}, ProviderRejected, "no such model"),
    ],
)
def test_http_errors_become_the_right_kind_of_provider_error(
    status: int, body: dict[str, Any], kind: type[ProviderError], fragment: str
) -> None:
    with pytest.raises(kind) as caught:
        provider_for(respond(status, body)).generate(REQUEST)
    assert fragment in str(caught.value)


def test_an_error_page_that_is_not_json_still_gives_a_clear_error() -> None:
    with pytest.raises(ProviderUnavailable, match="502: Bad gateway"):
        provider_for(respond(502, text="Bad gateway")).generate(REQUEST)


def test_a_rate_limit_carries_the_retry_after_hint_when_there_is_one() -> None:
    hinted = respond(429, {"message": "slow"}, headers={"retry-after": "12"})
    with pytest.raises(ProviderRateLimited) as caught:
        provider_for(hinted).generate(REQUEST)
    assert caught.value.retry_after_seconds == 12.0
    for headers in ({}, {"retry-after": "soon"}):
        with pytest.raises(ProviderRateLimited) as unhinted:
            provider_for(respond(429, {"message": "slow"}, headers=headers)).generate(REQUEST)
        assert unhinted.value.retry_after_seconds is None


def test_a_response_that_is_not_json_is_unavailable() -> None:
    with pytest.raises(ProviderUnavailable, match="not JSON"):
        provider_for(respond(200, text="<html>")).generate(REQUEST)


def test_network_failures_are_unavailable_and_never_leak_the_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout(f"timed out with {KEY}")

    with pytest.raises(ProviderUnavailable) as caught:
        provider_for(handler).generate(REQUEST)
    assert "ConnectTimeout" in str(caught.value)
    assert KEY not in str(caught.value)


def test_the_key_is_removed_from_error_messages() -> None:
    body = {"error": {"message": f"key {KEY} is not valid"}}
    with pytest.raises(ProviderRejected) as caught:
        provider_for(respond(400, body)).generate(REQUEST)
    assert KEY not in str(caught.value)
    assert "[key]" in str(caught.value)


def test_an_empty_key_is_refused() -> None:
    with pytest.raises(ValueError, match="API key"):
        GeminiProvider("")


REAL_DAILY_LIMIT = (
    "Rate limit exceeded for model gemini-3.6-flash (limit: 20 requests per day on Free Tier). "
    "Please retry in 21h9m5s or upgrade your tier at https://ai.dev/rate-limit."
)


def rate_limited(message: str, headers: dict[str, str] | None = None) -> ProviderRateLimited:
    handler = respond(429, {"message": message}, headers=headers)
    with pytest.raises(ProviderRateLimited) as caught:
        provider_for(handler).generate(REQUEST)
    return caught.value


def test_the_wait_is_read_from_the_message_of_a_real_daily_limit_error() -> None:
    error = rate_limited(REAL_DAILY_LIMIT)
    assert error.retry_after_seconds == 21 * 3600 + 9 * 60 + 5
    assert "20 requests per day" in str(error)


@pytest.mark.parametrize(
    ("message", "seconds"),
    [
        ("Please retry in 30s.", 30.0),
        ("Please retry in 2m.", 120.0),
        ("Please retry in 1h.", 3600.0),
        ("Please retry in 1m30.5s.", 90.5),
        ("Retry in 4h20m please", 4 * 3600 + 20 * 60),
    ],
)
def test_other_spellings_of_the_wait_are_read(message: str, seconds: float) -> None:
    assert rate_limited(message).retry_after_seconds == seconds


def test_the_header_wins_over_the_message_and_no_hint_means_none() -> None:
    assert rate_limited(REAL_DAILY_LIMIT, {"retry-after": "7"}).retry_after_seconds == 7.0
    assert rate_limited("Too many requests").retry_after_seconds is None
    assert rate_limited("Please retry in a while").retry_after_seconds is None


def test_a_key_that_starts_near_the_cut_of_a_long_message_is_still_removed() -> None:
    body = {"error": {"message": "x" * 290 + KEY}}
    with pytest.raises(ProviderRejected) as caught:
        provider_for(respond(400, body)).generate(REQUEST)
    text = str(caught.value)
    assert KEY[:8] not in text
    assert "[key]" in text
