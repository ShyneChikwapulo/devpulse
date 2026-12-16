import json
from collections.abc import Callable

import httpx
import pytest

from devpulse.notify.issues import IssueNotifier, NotifyError

TOKEN = "gh-token-value-123"
TITLE = "DevPulse: post 1 needs review"
Handler = Callable[[httpx.Request], httpx.Response]


def notifier(handler: Handler) -> IssueNotifier:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return IssueNotifier("owner/repo", TOKEN, client=client)


def test_an_issue_is_found_by_its_exact_title() -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"items": [{"title": TITLE}, {"title": "other"}]})

    found = notifier(handle)
    assert found.has_issue(TITLE)
    assert not found.has_issue("DevPulse: post 2 needs review")
    assert seen[0].url.path == "/search/issues"
    assert "repo:owner/repo" in seen[0].url.params["q"]
    assert "in:title" in seen[0].url.params["q"]
    assert seen[0].headers["authorization"] == f"Bearer {TOKEN}"


def test_a_title_that_only_starts_the_same_does_not_count() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"items": [{"title": "DevPulse: post 12 needs review"}]})

    assert not notifier(handle).has_issue(TITLE)


def test_an_issue_is_opened_with_a_title_and_a_body() -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(201, json={"number": 5})

    notifier(handle).open_issue(TITLE, "the body")
    assert seen[0].method == "POST"
    assert seen[0].url.path == "/repos/owner/repo/issues"
    assert json.loads(seen[0].content) == {"title": TITLE, "body": "the body"}


@pytest.mark.parametrize("status", [403, 404, 422, 500])
def test_a_refusal_is_an_error_that_says_the_status_and_hides_the_token(status: int) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"message": "nope"})

    with pytest.raises(NotifyError) as caught:
        notifier(handle).open_issue(TITLE, "body")
    assert str(status) in str(caught.value)
    assert TOKEN not in str(caught.value)


def test_an_unreachable_github_is_an_error() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route")

    with pytest.raises(NotifyError, match="could not reach GitHub"):
        notifier(handle).has_issue(TITLE)
