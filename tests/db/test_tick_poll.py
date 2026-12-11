import logging
from datetime import UTC, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy.orm import Session, sessionmaker

from devpulse.ingestion.github.contents import GitHubError
from devpulse.jobs.worker import Worker
from devpulse.tick.cli import main
from devpulse.tick.runner import TickConfig, run_tick
from tests.db.analysis_support import get_post
from tests.db.env import isolate_worker_environment
from tests.db.events import leethub_files
from tests.db.pipeline import ALLOWED, stored_posts
from tests.db.publish_support import NOW
from tests.db.review_support import analysed_post
from tests.ingestion.github.payloads import PROBLEM_README, ROOT_README, SOLUTION
from tests.ingestion.leethub.test_github import FakeReader
from tests.poll.fake_repo import FakeRepo
from tests.publish.fakes import FakeRasterizer

Sessions = sessionmaker[Session]
OWNER = "local"


def config() -> TickConfig:
    return TickConfig(
        owner_id=OWNER,
        zone=ZoneInfo("Africa/Johannesburg"),
        publish_at=time(15, 30),
        auto_approve=True,
        queue_analysis=False,
        analysis_retry=timedelta(minutes=30),
        base_branch="main",
        max_posts=3,
        max_per_day=1,
    )


def tick(sessions: Sessions, poll: object) -> tuple[str, ...]:
    return run_tick(
        Worker(sessions, {}, worker_id="w"),
        sessions,
        config(),
        repository=None,
        rasterizer=FakeRasterizer(),
        now=NOW,
        poll=poll,  # type: ignore[arg-type]
    )


def test_what_the_poller_reports_is_part_of_the_tick(sessions: Sessions) -> None:
    lines = tick(sessions, lambda moment: ("read 2 new commits from somewhere",))
    assert lines == ("read 2 new commits from somewhere",)


def test_a_failing_poll_is_one_warning_and_the_other_stages_still_run(
    sessions: Sessions, caplog: pytest.LogCaptureFixture
) -> None:
    post_id = analysed_post(sessions, owner_id=OWNER)

    def down(moment: datetime) -> tuple[str, ...]:
        raise GitHubError("GitHub returned 503 for /")

    with caplog.at_level(logging.WARNING, logger="devpulse.tick"):
        lines = tick(sessions, down)
    assert lines[0] == "polling for new solutions failed: GitHubError: GitHub returned 503 for /"
    assert f"approved post(s) {post_id}" in lines
    assert get_post(sessions, post_id).status == "approved"
    (record,) = [r for r in caplog.records if r.name == "devpulse.tick"]
    assert record.levelno == logging.WARNING
    assert record.exc_info is None


def test_a_bug_in_the_poller_still_logs_a_traceback(
    sessions: Sessions, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(moment: datetime) -> tuple[str, ...]:
        raise ValueError("a real bug")

    with caplog.at_level(logging.WARNING, logger="devpulse.tick"):
        lines = tick(sessions, broken)
    assert lines == ("polling for new solutions failed: ValueError: a real bug",)
    (record,) = [r for r in caplog.records if r.name == "devpulse.tick"]
    assert record.levelno == logging.ERROR
    assert record.exc_info is not None


@pytest.fixture
def configured(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, database_url: str) -> None:
    isolate_worker_environment(monkeypatch, tmp_path, database_url)
    monkeypatch.setenv("DEVPULSE_GITHUB_REPOSITORY", ALLOWED)


def test_the_command_follows_the_solutions_repository_and_processes_what_it_finds(
    sessions: Sessions,
    configured: None,
    fixtures_dir: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    files = leethub_files(fixtures_dir)
    fake = FakeRepo(ALLOWED)
    client = httpx.Client(transport=httpx.MockTransport(fake))
    reader = FakeReader(files)

    def run() -> int:
        return main(
            ["--once"],
            now=NOW,
            rasterizer=FakeRasterizer(),
            history_client=client,
            reader_for=lambda repository: reader,
        )

    assert run() == 0
    assert "now following" in capsys.readouterr().out
    old = NOW.astimezone(UTC) - timedelta(hours=1)
    fake.add([(PROBLEM_README, "added")], old)
    fake.add([(SOLUTION, "added")], old)
    fake.add([(ROOT_README, "modified")], old)
    assert run() == 0
    out = capsys.readouterr().out
    assert f"read 3 new commits from {ALLOWED}" in out
    assert "1 job(s) processed" in out
    (post,) = stored_posts(sessions)
    assert post.problem_key == "leetcode:0009:csharp"
