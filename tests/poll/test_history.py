from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from devpulse.ingestion.github.contents import GitHubError
from devpulse.poll.history import ChangedFile, Comparison, CursorLost, GitHubHistory
from tests.poll.fake_repo import REPOSITORY, FakeRepo, history_for

T0 = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
Handler = Callable[[httpx.Request], httpx.Response]


def raw_history(handler: Handler) -> GitHubHistory:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return GitHubHistory(REPOSITORY, client=client)


def canned(status: str, total: int = 0) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"status": status, "total_commits": total, "commits": []})

    return handler


def test_the_default_branch_and_its_head_are_read() -> None:
    fake = FakeRepo(branch="trunk")
    history = history_for(fake)
    assert history.default_branch() == "trunk"
    assert history.head_sha("trunk") == fake.head


def test_new_commits_come_back_oldest_first_with_their_times() -> None:
    fake = FakeRepo()
    base = fake.head
    first = fake.add([("a.txt", "added")], T0)
    second = fake.add([("b.txt", "added")], T0 + timedelta(minutes=1))
    comparison = history_for(fake).compare(base, "main")
    assert comparison.status == "ahead"
    assert [commit.sha for commit in comparison.commits] == [first, second]
    assert comparison.commits[0].timestamp == T0
    assert comparison.commits[1].timestamp == T0 + timedelta(minutes=1)


def test_the_order_does_not_depend_on_the_order_github_answers_in() -> None:
    fake = FakeRepo(newest_first=True)
    base = fake.head
    added = [fake.add([(f"{n}.txt", "added")], T0 + timedelta(minutes=n)) for n in range(5)]
    comparison = history_for(fake).compare(base, "main")
    assert [commit.sha for commit in comparison.commits] == added


def test_more_commits_than_fit_on_a_page_are_all_collected_in_order() -> None:
    fake = FakeRepo(newest_first=True)
    base = fake.head
    added = [fake.add([(f"{n}.txt", "added")], T0 + timedelta(minutes=n)) for n in range(230)]
    comparison = history_for(fake).compare(base, "main")
    assert [commit.sha for commit in comparison.commits] == added


def test_a_branch_with_nothing_new_is_identical() -> None:
    fake = FakeRepo()
    assert history_for(fake).compare(fake.head, "main") == Comparison("identical", ())


def test_a_commit_that_is_no_longer_in_the_history_is_a_lost_cursor() -> None:
    fake = FakeRepo()
    old = fake.head
    fake.add([("a.txt", "added")], T0)
    fake.rewrite()
    with pytest.raises(CursorLost, match="is not in the history of main"):
        history_for(fake).compare(old, "main")


def test_too_many_new_commits_to_follow_is_a_lost_cursor() -> None:
    fake = FakeRepo()
    base = fake.head
    for n in range(1005):
        fake.add([(f"{n}.txt", "added")], T0 + timedelta(seconds=n))
    with pytest.raises(CursorLost, match="more than 1000 new commits"):
        history_for(fake).compare(base, "main")


@pytest.mark.parametrize("status", ["behind", "diverged"])
def test_a_branch_that_is_not_ahead_carries_no_commits(status: str) -> None:
    result = raw_history(canned(status)).compare("a" * 40, "main")
    assert result == Comparison(status, ())


def test_every_kind_of_file_change_is_mapped() -> None:
    fake = FakeRepo()
    sha = fake.add(
        [
            ("new.txt", "renamed", "old.txt"),
            ("copy.txt", "copied"),
            ("edit.txt", "changed"),
            ("same.txt", "unchanged"),
            ("gone.txt", "removed"),
            ("plain.txt", "added"),
            ("mod.txt", "modified"),
        ],
        T0,
    )
    assert history_for(fake).commit_changes(sha) == (
        ChangedFile("old.txt", "removed"),
        ChangedFile("new.txt", "added"),
        ChangedFile("copy.txt", "added"),
        ChangedFile("edit.txt", "modified"),
        ChangedFile("gone.txt", "removed"),
        ChangedFile("plain.txt", "added"),
        ChangedFile("mod.txt", "modified"),
    )


def test_a_commit_with_hundreds_of_files_is_read_page_by_page() -> None:
    fake = FakeRepo()
    sha = fake.add([(f"d/{n}.txt", "added") for n in range(250)], T0)
    changes = history_for(fake).commit_changes(sha)
    assert [change.path for change in changes] == [f"d/{n}.txt" for n in range(250)]


def test_a_folder_lists_the_files_directly_inside_it() -> None:
    fake = FakeRepo()
    fake.contents = {
        "0001-two-sum/README.md": "x",
        "0001-two-sum/0001-two-sum.cs": "y",
        "0001-two-sum/deep/ignored.txt": "z",
        "0002-other/README.md": "w",
    }
    history = history_for(fake)
    assert history.list_folder("0001-two-sum", "main") == (
        "0001-two-sum/0001-two-sum.cs",
        "0001-two-sum/README.md",
    )
    assert history.list_folder("/0001-two-sum/", "main")[0] == "0001-two-sum/0001-two-sum.cs"
    assert history.list_folder("missing", "main") == ()


def test_a_path_that_is_a_file_is_not_a_folder() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"type": "file", "path": "README.md"})

    with pytest.raises(GitHubError, match="is not a folder"):
        raw_history(handler).list_folder("README.md", "main")


def test_the_last_commit_that_touched_a_folder() -> None:
    fake = FakeRepo()
    fake.add([("0001-two-sum/README.md", "added")], T0)
    touched = fake.add([("0001-two-sum/code.cs", "added")], T0 + timedelta(hours=1))
    fake.add([("0002-other/README.md", "added")], T0 + timedelta(hours=2))
    last = history_for(fake).last_commit_of("0001-two-sum", "main")
    assert last is not None
    assert (last.sha, last.timestamp) == (touched, T0 + timedelta(hours=1))
    assert history_for(fake).last_commit_of("nothing-here", "main") is None


def test_the_token_is_sent_in_a_header_only_when_there_is_one() -> None:
    fake = FakeRepo()
    history_for(fake, token="secret-token-value").default_branch()
    history_for(fake).default_branch()
    with_token, without = fake.requests
    assert with_token.headers["authorization"] == "Bearer secret-token-value"
    assert "secret-token-value" not in str(with_token.url)
    assert "authorization" not in without.headers
    assert without.headers["x-github-api-version"] == "2022-11-28"


@pytest.mark.parametrize("status", [403, 404, 500, 503])
def test_a_failing_github_is_a_transient_error(status: int) -> None:
    fake = FakeRepo()
    fake.fail_with = status
    with pytest.raises(GitHubError, match=str(status)) as caught:
        history_for(fake).head_sha("main")
    assert caught.value.transient is True


def test_network_trouble_is_reported_without_the_token() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timed out with secret-token-value")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    history = GitHubHistory(REPOSITORY, token="secret-token-value", client=client)
    with pytest.raises(GitHubError) as caught:
        history.default_branch()
    assert "ConnectTimeout" in str(caught.value)
    assert "secret-token-value" not in str(caught.value)


def test_answers_that_are_not_what_github_documents_are_errors() -> None:
    def html(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>")

    def odd(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"status": "ahead", "total_commits": "many", "commits": []})

    with pytest.raises(GitHubError, match="not JSON"):
        raw_history(html).default_branch()
    with pytest.raises(GitHubError, match="unexpected comparison"):
        raw_history(odd).compare("a" * 40, "main")
    with pytest.raises(GitHubError, match="default branch"):
        raw_history(lambda request: httpx.Response(200, json={})).default_branch()
    with pytest.raises(GitHubError, match="unexpected commit id"):
        raw_history(lambda request: httpx.Response(200, json={"commit": {"sha": "x"}})).head_sha(
            "m"
        )


def test_a_repository_name_must_look_like_owner_slash_name() -> None:
    with pytest.raises(ValueError, match="owner/name"):
        GitHubHistory("not a repository")
