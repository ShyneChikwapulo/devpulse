from collections.abc import Callable

import httpx
import pytest

from devpulse.ingestion.github.contents import GitHubContentsReader, GitHubError, describe_failure
from devpulse.poll.history import GitHubHistory

REPOSITORY = "owner/solutions"
LIMITED = {"message": "API rate limit exceeded for 203.0.113.9."}


def client_answering(
    status: int, body: object = None, headers: dict[str, str] | None = None
) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        if body is None:
            return httpx.Response(status, headers=headers)
        return httpx.Response(status, json=body, headers=headers)

    return httpx.Client(transport=httpx.MockTransport(handler))


def history_error(
    status: int,
    body: object = None,
    headers: dict[str, str] | None = None,
    *,
    token: str | None = None,
) -> str:
    history = GitHubHistory(REPOSITORY, token=token, client=client_answering(status, body, headers))
    with pytest.raises(GitHubError) as caught:
        history.default_branch()
    return str(caught.value)


def test_a_rate_limit_without_a_token_says_what_github_said_and_what_to_set() -> None:
    message = history_error(403, LIMITED, {"x-ratelimit-remaining": "0"})
    assert message.startswith("GitHub returned 403 for /: API rate limit exceeded for 203.0.113.9.")
    assert message.endswith("Set DEVPULSE_GITHUB_TOKEN, because a token raises the limit")


def test_a_rate_limit_with_a_token_does_not_suggest_setting_one() -> None:
    message = history_error(403, LIMITED, token="a-token-value")
    assert "rate limit exceeded" in message
    assert "The rate limit was reached and resets within the hour" in message
    assert "Set DEVPULSE_GITHUB_TOKEN" not in message
    assert "a-token-value" not in message


def test_the_limit_header_alone_is_enough_to_add_the_hint() -> None:
    message = history_error(403, {"message": "Forbidden"}, {"x-ratelimit-remaining": "0"})
    assert message.startswith("GitHub returned 403 for /: Forbidden")
    assert "Set DEVPULSE_GITHUB_TOKEN" in message


def test_any_other_explanation_from_github_is_shown() -> None:
    assert history_error(404, {"message": "Not Found"}) == "GitHub returned 404 for /: Not Found"


def test_without_an_explanation_the_message_is_unchanged() -> None:
    assert history_error(500) == "GitHub returned 500 for /"
    assert history_error(502, ["not", "a", "mapping"]) == "GitHub returned 502 for /"
    assert history_error(502, {"message": 5}) == "GitHub returned 502 for /"
    assert history_error(502, {"message": "   "}) == "GitHub returned 502 for /"


def test_a_long_explanation_is_collapsed_and_cut_short() -> None:
    message = history_error(500, {"message": "word  " * 100})
    assert "  " not in message
    assert len(message) < 260


def test_the_contents_reader_explains_a_rate_limit_for_the_file_it_was_reading() -> None:
    reader = GitHubContentsReader(REPOSITORY, client=client_answering(403, LIMITED))
    with pytest.raises(GitHubError) as caught:
        reader.read_text("README.md", "a" * 40)
    message = str(caught.value)
    assert message.startswith("GitHub returned 403 for README.md: API rate limit exceeded")
    assert "Set DEVPULSE_GITHUB_TOKEN" in message


def test_the_contents_reader_with_a_token_gets_the_other_hint() -> None:
    reader = GitHubContentsReader(
        REPOSITORY, token="a-token-value", client=client_answering(403, LIMITED)
    )
    with pytest.raises(GitHubError, match="resets within the hour") as caught:
        reader.read_text("README.md", "a" * 40)
    assert "a-token-value" not in str(caught.value)


def test_a_missing_file_is_still_not_an_error_of_this_kind() -> None:
    reader = GitHubContentsReader(
        REPOSITORY, client=client_answering(404, {"message": "Not Found"})
    )
    with pytest.raises(FileNotFoundError):
        reader.read_text("missing.md", "a" * 40)


def describe(status: int, **kwargs: object) -> Callable[[bool], str]:
    response = httpx.Response(status, **kwargs)  # type: ignore[arg-type]
    return lambda authenticated: describe_failure(response, "x", authenticated=authenticated)


def test_the_description_depends_only_on_the_response_and_whether_a_token_was_sent() -> None:
    call = describe(429, json={"message": "Too many requests, rate limit hit"})
    assert call(False).endswith("Set DEVPULSE_GITHUB_TOKEN, because a token raises the limit")
    assert call(True).endswith("The rate limit was reached and resets within the hour")
