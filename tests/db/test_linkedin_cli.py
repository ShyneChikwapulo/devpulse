from pathlib import Path

import pytest
from sqlalchemy.orm import Session, sessionmaker

from devpulse.linkedin.cli import main
from devpulse.linkedin.store import claim_next, mark_uncertain, queue_deliveries
from tests.db.env import isolate_worker_environment
from tests.db.publish_support import NOW, OWNER
from tests.db.test_linkedin_store import LONG_AGO, publish

Sessions = sessionmaker[Session]


@pytest.fixture
def configured(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, database_url: str) -> None:
    isolate_worker_environment(monkeypatch, tmp_path, database_url)


def uncertain_post(sessions: Sessions) -> int:
    post_id = publish(sessions, number=1, slug="two-sum")
    with sessions.begin() as session:
        queue_deliveries(session, OWNER, since=LONG_AGO)
    with sessions.begin() as session:
        record = claim_next(session, OWNER, now=NOW)
    assert record is not None
    with sessions.begin() as session:
        mark_uncertain(session, record.id, error="timed out", now=NOW)
    return post_id


def test_status_says_so_when_nothing_was_queued(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["status"]) == 0
    assert "no posts have been queued" in capsys.readouterr().out


def test_status_counts_the_posts_and_explains_the_ones_that_wait(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    post_id = uncertain_post(sessions)
    assert main(["status"]) == 0
    out = capsys.readouterr().out
    assert "LinkedIn posts: 1 uncertain" in out
    assert f"post {post_id}: uncertain after 1 attempt(s) (timed out)" in out


def test_resolve_records_an_uncertain_post_as_sent(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    post_id = uncertain_post(sessions)
    assert main(["resolve", str(post_id), "--sent"]) == 0
    assert f"post {post_id} is recorded as sent" in capsys.readouterr().out
    assert main(["status"]) == 0
    assert "1 sent" in capsys.readouterr().out


def test_resolve_can_send_an_uncertain_post_again(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    post_id = uncertain_post(sessions)
    assert main(["resolve", str(post_id), "--retry"]) == 0
    assert "will be tried again" in capsys.readouterr().out
    assert main(["status"]) == 0
    assert "1 pending" in capsys.readouterr().out


def test_resolve_refuses_a_post_that_is_not_uncertain(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    post_id = uncertain_post(sessions)
    assert main(["resolve", str(post_id), "--sent"]) == 0
    capsys.readouterr()
    assert main(["resolve", str(post_id), "--sent"]) == 1
    assert "is sent, not uncertain" in capsys.readouterr().err


def test_resolve_for_an_unknown_post_says_so(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["resolve", "999999", "--retry"]) == 1
    assert "no LinkedIn delivery for post 999999" in capsys.readouterr().err
