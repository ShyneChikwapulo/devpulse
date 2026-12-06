from pathlib import Path

import pytest
from sqlalchemy.orm import Session, sessionmaker

from devpulse.db.models import PostStatus
from devpulse.jobs.run import main
from tests.analysis.fakes import ScriptedProvider
from tests.analysis.golden import analysis, as_json, claim, opinion
from tests.db.analysis_support import create_post, get_post
from tests.db.events import leethub_files
from tests.db.pipeline import sequence_push, store_delivery, stored_posts
from tests.ingestion.leethub.test_github import FakeReader

Sessions = sessionmaker[Session]


@pytest.fixture
def configured(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, database_url: str) -> None:
    monkeypatch.chdir(tmp_path)
    for variable in ("GITHUB_REPOSITORY", "GITHUB_TOKEN", "ANALYSIS_PROVIDER", "OWNER_ID"):
        monkeypatch.delenv(f"DEVPULSE_{variable}", raising=False)
    monkeypatch.setenv("DEVPULSE_DATABASE_URL", database_url)


def test_queueing_analysis_needs_a_provider(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["--once", "--queue-analysis"]) == 2
    assert "DEVPULSE_ANALYSIS_PROVIDER" in capsys.readouterr().err


def test_an_unknown_provider_is_a_configuration_error(
    sessions: Sessions,
    configured: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("DEVPULSE_ANALYSIS_PROVIDER", "Nope")
    assert main(["--once"]) == 2
    assert "'nope'" in capsys.readouterr().err


def test_queued_analysis_is_run_in_the_same_command(
    sessions: Sessions,
    configured: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("DEVPULSE_OWNER_ID", "owner-1")
    post_id = create_post(sessions)
    provider = ScriptedProvider([as_json(analysis()), as_json(opinion())])
    assert main(["--once", "--queue-analysis"], provider=provider) == 0
    output = capsys.readouterr().out
    assert "1 analysis job(s) queued" in output
    assert "(analyse_post): succeeded" in output
    assert get_post(sessions, post_id).status == PostStatus.READY


def test_a_delivery_is_processed_and_its_post_analysed_in_one_run(
    sessions: Sessions,
    configured: None,
    fixtures_dir: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    store_delivery(sessions, sequence_push())
    reader = FakeReader(leethub_files(fixtures_dir))
    log_n = claim("O(log n)", [10, 14], "The loop divides x by ten each time.")
    replies = [as_json(analysis(time_complexity=log_n)), as_json(opinion(time="O(log n)"))]
    provider = ScriptedProvider(replies)
    assert main(["--once"], reader_for=lambda repository: reader, provider=provider) == 0
    output = capsys.readouterr().out
    assert "(process_delivery): succeeded" in output
    assert "(analyse_post): succeeded" in output
    assert "2 job(s) processed" in output
    (post,) = stored_posts(sessions)
    assert post.status == PostStatus.READY
