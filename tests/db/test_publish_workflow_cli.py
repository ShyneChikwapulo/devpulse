from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
from sqlalchemy.orm import Session, sessionmaker

from devpulse.publish.cli import main
from devpulse.publish.store import list_publications
from tests.db.analysis_support import get_post
from tests.db.env import isolate_worker_environment
from tests.db.publish_support import NOW, approved_post
from tests.publish import fake_github as gh
from tests.publish.fakes import FakeRasterizer

Sessions = sessionmaker[Session]


@pytest.fixture
def configured(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, database_url: str) -> None:
    isolate_worker_environment(monkeypatch, tmp_path, database_url)
    monkeypatch.setenv("DEVPULSE_PORTFOLIO_REPOSITORY", f"{gh.OWNER}/{gh.NAME}")
    monkeypatch.setenv("DEVPULSE_PORTFOLIO_TOKEN", gh.TOKEN)
    monkeypatch.setenv("DEVPULSE_TIMEZONE", "Africa/Johannesburg")


def run(handler: Callable[[httpx.Request], httpx.Response], *argv: str) -> int:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return main(list(argv), now=NOW, rasterizer=FakeRasterizer(), http_client=client)


def test_publishing_checking_the_status_and_syncing_a_merge(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    post_id = approved_post(sessions)
    fake = gh.FakeGitHub()
    assert run(fake, "publish") == 0
    out = capsys.readouterr().out
    assert "opened pull request #1 with 1 post(s): https://github.com/owner/portfolio/pull/1" in out
    assert "merge it on GitHub" in out
    assert run(fake, "status") == 0
    status = capsys.readouterr().out
    assert "open" in status
    assert "#1" in status
    assert "Add LeetCode 1: Two Sum" in status
    assert "https://github.com/owner/portfolio/pull/1" in status
    assert f"post {post_id}  leetcode:0001:csharp  Two Sum" in status
    assert run(fake, "sync") == 0
    assert "pull request #1 is open" in capsys.readouterr().out
    fake.merge(1)
    assert run(fake, "sync") == 0
    synced = capsys.readouterr().out
    assert "pull request #1 is merged" in synced
    assert f"post {post_id} is now published" in synced
    assert get_post(sessions, post_id).status == "published"
    assert run(fake, "sync") == 0
    assert "no open pull requests" in capsys.readouterr().out


def test_publishing_with_nothing_approved_says_so(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(gh.FakeGitHub(), "publish") == 0
    assert "no approved posts to publish" in capsys.readouterr().out


def test_the_daily_limit_is_explained_and_force_allows_one_more(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = gh.FakeGitHub()
    approved_post(sessions, number=1, slug="a")
    assert run(fake, "publish") == 0
    approved_post(sessions, number=2, slug="b")
    capsys.readouterr()
    assert run(fake, "publish") == 0
    assert "the limit is 1" in capsys.readouterr().out
    assert run(fake, "publish", "--force") == 0
    assert "opened pull request #2" in capsys.readouterr().out


def test_the_most_posts_per_pull_request_is_checked(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(gh.FakeGitHub(), "publish", "--max-posts", "0") == 2
    assert "--max-posts must be between 1 and 10" in capsys.readouterr().err


def test_a_publication_that_could_not_open_can_be_abandoned(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    post_id = approved_post(sessions)

    def down(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"message": "unavailable"})

    assert run(down, "publish") == 1
    assert "error: GitHub returned 503" in capsys.readouterr().err
    assert get_post(sessions, post_id).status == "publishing"
    with sessions() as session:
        (record,) = list_publications(session, "local")
    assert run(down, "abandon", str(record.id)) == 0
    out = capsys.readouterr().out
    assert f"publication {record.id} abandoned" in out
    assert f"post {post_id} is now approved" in out
    assert get_post(sessions, post_id).status == "approved"
    assert run(gh.FakeGitHub(), "publish") == 0


def test_abandoning_what_does_not_exist_is_an_error(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(gh.FakeGitHub(), "abandon", "99") == 1
    assert "publication 99 does not exist" in capsys.readouterr().err


def test_the_status_of_an_empty_database(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(gh.FakeGitHub(), "status") == 0
    assert "no publications" in capsys.readouterr().out


def test_publishing_without_portfolio_settings_names_them(
    sessions: Sessions,
    configured: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("DEVPULSE_PORTFOLIO_TOKEN")
    assert main(["publish"]) == 2
    assert "DEVPULSE_PORTFOLIO_TOKEN" in capsys.readouterr().err
