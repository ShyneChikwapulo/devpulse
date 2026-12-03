from collections.abc import Callable

import httpx
import pytest

from devpulse.ingestion.github.contents import GitHubContentsReader, GitHubError

SHA = "34968dba224364485ce7df9175cb24506aa86515"
Handler = Callable[[httpx.Request], httpx.Response]


def reader_for(handler: Handler, token: str | None = None) -> GitHubContentsReader:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return GitHubContentsReader("owner/repo", token=token, client=client)


def test_a_file_is_read_at_the_given_commit() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content="hello \u00e9".encode())

    text = reader_for(handler).read_text("0001-two-sum/README.md", SHA)
    assert text == "hello \u00e9"
    (request,) = seen
    assert request.url.path == "/repos/owner/repo/contents/0001-two-sum/README.md"
    assert request.url.params["ref"] == SHA
    assert request.headers["accept"] == "application/vnd.github.raw+json"
    assert request.headers["x-github-api-version"] == "2022-11-28"
    assert "authorization" not in request.headers


def test_a_token_is_sent_as_a_bearer_credential() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"x")

    reader_for(handler, token="secret-token").read_text("a.cs", SHA)
    assert seen[0].headers["authorization"] == "Bearer secret-token"


def test_paths_are_percent_encoded() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"x")

    reader_for(handler).read_text("dir/a b#c.cs", SHA)
    assert b"dir/a%20b%23c.cs" in seen[0].url.raw_path


def test_a_missing_file_raises_file_not_found() -> None:
    reader = reader_for(lambda request: httpx.Response(404))
    with pytest.raises(FileNotFoundError):
        reader.read_text("missing.cs", SHA)


@pytest.mark.parametrize("status", [401, 403, 429, 500, 503])
def test_other_failures_are_github_errors_not_missing_files(status: int) -> None:
    reader = reader_for(lambda request: httpx.Response(status))
    with pytest.raises(GitHubError, match=str(status)):
        reader.read_text("a.cs", SHA)


def test_a_network_failure_is_a_github_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom")

    with pytest.raises(GitHubError, match="could not reach"):
        reader_for(handler).read_text("a.cs", SHA)


def test_binary_content_is_a_github_error() -> None:
    reader = reader_for(lambda request: httpx.Response(200, content=b"\xff\xfe\x00"))
    with pytest.raises(GitHubError, match="UTF-8"):
        reader.read_text("a.cs", SHA)


@pytest.mark.parametrize("repository", ["", "owner", "a/b/c", "a b/c"])
def test_a_repository_must_be_owner_slash_name(repository: str) -> None:
    with pytest.raises(ValueError, match="owner/name"):
        GitHubContentsReader(repository)
