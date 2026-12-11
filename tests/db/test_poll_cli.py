from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy.orm import Session, sessionmaker

from devpulse.poll.cli import main
from tests.db.env import isolate_worker_environment
from tests.db.events import leethub_files
from tests.db.pipeline import ALLOWED, stored_posts
from tests.ingestion.github.payloads import PROBLEM_README, ROOT_README, SOLUTION
from tests.poll.fake_repo import FakeRepo

Sessions = sessionmaker[Session]
NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
OLD = NOW - timedelta(hours=1)


@pytest.fixture
def configured(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, database_url: str) -> None:
    isolate_worker_environment(monkeypatch, tmp_path, database_url)
    monkeypatch.setenv("DEVPULSE_GITHUB_REPOSITORY", ALLOWED)


def run(fake: FakeRepo, *argv: str) -> int:
    client = httpx.Client(transport=httpx.MockTransport(fake))
    return main(list(argv), http_client=client, now=NOW)


def test_once_starts_following_and_then_reads_what_is_new(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeRepo(ALLOWED)
    assert run(fake, "status") == 0
    assert "not following" in capsys.readouterr().out
    assert run(fake, "once") == 0
    assert "now following" in capsys.readouterr().out
    assert run(fake, "once") == 0
    assert capsys.readouterr().out.strip() == "nothing new"
    fake.add([(PROBLEM_README, "added")], OLD)
    fake.add([(SOLUTION, "added")], OLD)
    assert run(fake, "once") == 0
    assert f"read 2 new commits from {ALLOWED}" in capsys.readouterr().out
    assert run(fake, "status") == 0
    assert f"following {ALLOWED} (main) at {fake.head[:10]}" in capsys.readouterr().out


def test_import_queues_a_folder_and_says_so_the_second_time(
    sessions: Sessions, configured: None, fixtures_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeRepo(ALLOWED)
    fake.contents = leethub_files(fixtures_dir)
    assert run(fake, "import", "0001-two-sum") == 0
    assert "queued 0001-two-sum" in capsys.readouterr().out
    assert run(fake, "import", "0001-two-sum") == 0
    assert "already imported" in capsys.readouterr().out
    assert stored_posts(sessions) == []


def test_a_missing_folder_is_an_error(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(FakeRepo(ALLOWED), "import", "9999-nothing") == 1
    assert "is not a folder with files" in capsys.readouterr().err


def test_a_failing_github_is_an_error_not_a_crash(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeRepo(ALLOWED)
    fake.fail_with = 503
    assert run(fake, "once") == 1
    assert "error: GitHub returned 503" in capsys.readouterr().err


def test_without_a_repository_setting_it_says_which_one_is_missing(
    sessions: Sessions,
    configured: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("DEVPULSE_GITHUB_REPOSITORY")
    assert main(["once"]) == 2
    assert "DEVPULSE_GITHUB_REPOSITORY" in capsys.readouterr().err


def test_a_commit_added_to_the_root_readme_alone_is_read_without_error(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeRepo(ALLOWED)
    assert run(fake, "once") == 0
    fake.add([(ROOT_README, "modified")], OLD)
    assert run(fake, "once") == 0
    assert "read 1 new commit" in capsys.readouterr().out
