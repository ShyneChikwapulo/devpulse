from collections.abc import Callable

import httpx
import pytest

from devpulse.publish.errors import PublishRateLimited, PublishRejected, PublishUnavailable
from devpulse.publish.github import PortfolioRepository
from devpulse.publish.model import PlannedCommit, PublishFile, PullRequest
from tests.publish.fake_github import BASE, NAME, OWNER, TOKEN, FakeGitHub

BRANCH = "devpulse/2026-12-09-abc12345"
Handler = Callable[[httpx.Request], httpx.Response]
IMAGE = bytes(range(256)) * 4


def repo_for(handler: Handler, *, clock: Callable[[], float] = lambda: 0.0) -> PortfolioRepository:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return PortfolioRepository(f"{OWNER}/{NAME}", TOKEN, client=client, clock=clock)


def commits() -> list[PlannedCommit]:
    first = PlannedCommit(
        "add one", (PublishFile("post/one.md", b"one"), PublishFile("img/one.webp", IMAGE))
    )
    second = PlannedCommit(
        "add two", (PublishFile("post/two.md", b"two"), PublishFile("post/one.md", b"one edited"))
    )
    return [first, second]


def open_pr(repo: PortfolioRepository, *, branch: str = BRANCH) -> PullRequest:
    return repo.open_pull_request(
        branch=branch, base=BASE, commits=commits(), title="Add posts", body="Please check."
    )


def always(status: int, body: object = None, headers: dict[str, str] | None = None) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json=body or {"message": "x"}, headers=headers)

    return handler


def test_the_commits_are_chained_on_the_base_branch_in_order() -> None:
    fake = FakeGitHub(base_files={"keep.txt": b"keep"})
    base_head = fake.refs[BASE]
    open_pr(repo_for(fake))
    assert fake.branch_messages(BRANCH) == ["add two", "add one", "root"]
    assert fake.refs[BASE] == base_head
    assert fake.branch_files(BRANCH) == {
        "keep.txt": b"keep",
        "post/one.md": b"one edited",
        "post/two.md": b"two",
        "img/one.webp": IMAGE,
    }


def test_the_pull_request_is_opened_from_the_branch_with_the_given_text() -> None:
    fake = FakeGitHub()
    pull = open_pr(repo_for(fake))
    assert pull == PullRequest(1, f"https://github.com/{OWNER}/{NAME}/pull/1", "open", False)
    (sent,) = fake.pulls
    assert (sent["head"]["ref"], sent["base"]["ref"]) == (BRANCH, BASE)
    assert (sent["title"], sent["body"]) == ("Add posts", "Please check.")


def test_asking_again_returns_the_same_pull_request_and_writes_nothing() -> None:
    fake = FakeGitHub()
    repo = repo_for(fake)
    first = open_pr(repo)
    writes = fake.count("POST")
    assert open_pr(repo) == first
    assert fake.count("POST") == writes
    assert len(fake.pulls) == 1


def test_a_branch_left_without_a_pull_request_only_gets_its_pull_request() -> None:
    fake = FakeGitHub()
    repo = repo_for(fake)
    open_pr(repo)
    fake.pulls.clear()
    objects = fake.count("POST", "/git/")
    pull = open_pr(repo)
    assert pull.number == 1
    assert fake.count("POST", "/git/") == objects
    assert len(fake.pulls) == 1


def test_a_branch_created_by_someone_else_in_the_meantime_is_tolerated() -> None:
    fake = FakeGitHub()
    fake.refs[BRANCH] = fake.refs[BASE]
    state = {"first": True}

    def racing(request: httpx.Request) -> httpx.Response:
        if (
            request.method == "GET"
            and request.url.path.endswith(f"/git/ref/heads/{BRANCH}")
            and state["first"]
        ):
            state["first"] = False
            return httpx.Response(404, json={"message": "Not Found"})
        return fake(request)

    assert open_pr(repo_for(racing)).number == 1


def test_a_pull_request_needs_a_commit_and_a_base_branch_that_exists() -> None:
    repo = repo_for(FakeGitHub())
    with pytest.raises(ValueError, match="at least one commit"):
        repo.open_pull_request(branch=BRANCH, base=BASE, commits=[], title="t", body="b")
    with pytest.raises(PublishRejected, match="branch develop was not found"):
        repo.open_pull_request(
            branch=BRANCH, base="develop", commits=commits(), title="t", body="b"
        )


def test_the_state_of_a_pull_request_can_be_read_before_and_after_merging() -> None:
    fake = FakeGitHub()
    repo = repo_for(fake)
    open_pr(repo)
    assert repo.get_pull_request(1) == PullRequest(1, fake.pulls[0]["html_url"], "open", False)
    fake.merge(1)
    merged = repo.get_pull_request(1)
    assert (merged.state, merged.merged) == ("closed", True)
    assert repo.find_pull_request(BRANCH) == merged


def test_a_pull_request_closed_without_merging_is_not_merged() -> None:
    fake = FakeGitHub()
    repo = repo_for(fake)
    open_pr(repo)
    fake.close(1)
    closed = repo.get_pull_request(1)
    assert (closed.state, closed.merged) == ("closed", False)


def test_requests_carry_the_token_in_a_header_and_the_api_version() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"object": {"sha": "abc"}})

    assert repo_for(handler).branch_head("main") == "abc"
    (request,) = seen
    assert request.headers["authorization"] == f"Bearer {TOKEN}"
    assert request.headers["accept"] == "application/vnd.github+json"
    assert request.headers["x-github-api-version"] == "2022-11-28"
    assert TOKEN not in str(request.url)


def test_a_branch_that_does_not_exist_has_no_head() -> None:
    assert repo_for(FakeGitHub()).branch_head("nope") is None


def test_a_wrong_token_is_rejected_with_a_clear_message() -> None:
    fake = FakeGitHub()
    client = httpx.Client(transport=httpx.MockTransport(fake))
    repo = PortfolioRepository(f"{OWNER}/{NAME}", "wrong-token", client=client)
    with pytest.raises(PublishRejected, match="401.*expired or revoked"):
        repo.branch_head(BASE)


def test_a_missing_permission_is_named_from_the_response_header() -> None:
    handler = always(
        403,
        {"message": "Resource not accessible by personal access token"},
        {"x-accepted-github-permissions": "contents=write"},
    )
    with pytest.raises(PublishRejected, match="needs: contents=write"):
        repo_for(handler).get_pull_request(1)


def test_a_primary_rate_limit_waits_until_the_reset_time() -> None:
    handler = always(
        403,
        {"message": "API rate limit exceeded for user"},
        {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1090"},
    )
    with pytest.raises(PublishRateLimited) as caught:
        repo_for(handler, clock=lambda: 1000.0).get_pull_request(1)
    assert caught.value.retry_after_seconds == 90.0


def test_a_secondary_rate_limit_and_a_429_use_retry_after() -> None:
    secondary = always(
        403, {"message": "You have exceeded a secondary rate limit"}, {"retry-after": "60"}
    )
    with pytest.raises(PublishRateLimited) as first:
        repo_for(secondary).get_pull_request(1)
    assert first.value.retry_after_seconds == 60.0
    with pytest.raises(PublishRateLimited) as second:
        repo_for(always(429, headers={"retry-after": "12"})).get_pull_request(1)
    assert second.value.retry_after_seconds == 12.0
    with pytest.raises(PublishRateLimited) as third:
        repo_for(always(429)).get_pull_request(1)
    assert third.value.retry_after_seconds is None


def test_a_missing_object_and_a_refused_request_are_rejections() -> None:
    with pytest.raises(PublishRejected, match="404.*cannot see it"):
        repo_for(FakeGitHub()).get_pull_request(99)
    with pytest.raises(PublishRejected, match="422: Validation Failed"):
        repo_for(always(422, {"message": "Validation Failed"})).get_pull_request(1)


@pytest.mark.parametrize("status", [408, 500, 502, 503])
def test_server_trouble_is_worth_trying_again(status: int) -> None:
    with pytest.raises(PublishUnavailable):
        repo_for(always(status)).get_pull_request(1)


def test_network_trouble_is_worth_trying_again_and_never_shows_the_token() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout(f"timed out with {TOKEN}")

    with pytest.raises(PublishUnavailable) as caught:
        repo_for(handler).get_pull_request(1)
    assert "ConnectTimeout" in str(caught.value)
    assert TOKEN not in str(caught.value)


def test_the_token_is_removed_from_error_messages() -> None:
    handler = always(401, {"message": f"bad credentials {TOKEN}"})
    with pytest.raises(PublishRejected) as caught:
        repo_for(handler).get_pull_request(1)
    assert TOKEN not in str(caught.value)
    assert "[token]" in str(caught.value)


def test_a_response_that_is_not_json_or_lacks_a_field_is_unavailable() -> None:
    def html(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>")

    with pytest.raises(PublishUnavailable, match="not JSON"):
        repo_for(html).get_pull_request(1)
    with pytest.raises(PublishUnavailable, match="unexpected response"):
        repo_for(always(200, {"unrelated": 1})).get_pull_request(1)


def test_the_repository_and_token_are_validated() -> None:
    with pytest.raises(ValueError, match="owner/name"):
        PortfolioRepository("not a repository", TOKEN)
    with pytest.raises(ValueError, match="token"):
        PortfolioRepository(f"{OWNER}/{NAME}", "")


def test_a_read_only_check_reports_what_works_and_writes_nothing() -> None:
    fake = FakeGitHub()
    lines = repo_for(fake).check_access(BASE)
    assert lines[0].startswith(f"repository {OWNER}/{NAME} is reachable (private)")
    assert lines[1].startswith(f"branch {BASE} is at ")
    assert "pull requests can be read" in lines
    assert lines[-1] == "writing was not tested; run again with --write"
    assert fake.count("POST") == 0
    assert fake.count("DELETE") == 0


def test_a_write_check_makes_and_deletes_a_throw_away_branch() -> None:
    fake = FakeGitHub()
    lines = repo_for(fake).check_access(BASE, write=True)
    assert lines[-1] == "a branch could be created and deleted, so contents can be written"
    assert fake.count("POST", "/git/refs") == 1
    assert fake.count("DELETE", "/git/refs/heads/devpulse/access-check-") == 1
    assert list(fake.refs) == [BASE]


def test_a_write_check_names_the_missing_permission() -> None:
    fake = FakeGitHub()

    def read_only(request: httpx.Request) -> httpx.Response:
        if request.method in ("POST", "DELETE"):
            return httpx.Response(
                403,
                json={"message": "Resource not accessible by personal access token"},
                headers={"x-accepted-github-permissions": "contents=write"},
            )
        return fake(request)

    with pytest.raises(PublishRejected, match="needs: contents=write"):
        repo_for(read_only).check_access(BASE, write=True)
    assert list(fake.refs) == [BASE]


def test_a_token_that_starts_near_the_cut_of_a_long_message_is_still_removed() -> None:
    handler = always(401, {"message": "x" * 290 + TOKEN})
    with pytest.raises(PublishRejected) as caught:
        repo_for(handler).get_pull_request(1)
    text = str(caught.value)
    assert TOKEN[:8] not in text
    assert "[token]" in text
