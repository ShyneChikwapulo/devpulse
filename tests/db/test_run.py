from pathlib import Path

import pytest
from sqlalchemy.orm import Session, sessionmaker

from devpulse.jobs.run import main
from tests.db.events import leethub_files
from tests.db.pipeline import queue_job_for, sequence_push, store_delivery, stored_posts
from tests.ingestion.leethub.test_github import FakeReader

Sessions = sessionmaker[Session]


@pytest.fixture
def configured(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, database_url: str) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DEVPULSE_GITHUB_REPOSITORY", raising=False)
    monkeypatch.delenv("DEVPULSE_GITHUB_TOKEN", raising=False)
    monkeypatch.setenv("DEVPULSE_DATABASE_URL", database_url)


def test_once_processes_the_queue_and_reports(
    sessions: Sessions,
    configured: None,
    fixtures_dir: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    store_delivery(sessions, sequence_push())
    reader = FakeReader(leethub_files(fixtures_dir))
    assert main(["--once"], reader_for=lambda repository: reader) == 0
    output = capsys.readouterr().out
    assert "process_delivery): succeeded" in output
    assert "1 job(s) processed" in output
    assert len(stored_posts(sessions)) == 1


def test_a_dead_job_makes_the_command_fail(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    queue_job_for(sessions, "ghost")
    assert main(["--once"], reader_for=lambda repository: FakeReader({})) == 1
    assert "dead" in capsys.readouterr().out


def test_an_empty_queue_is_a_clean_exit(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--once"], reader_for=lambda repository: FakeReader({})) == 0
    assert "0 job(s) processed" in capsys.readouterr().out
