from datetime import datetime
from pathlib import Path

from sqlalchemy.orm import Session, sessionmaker

from devpulse.tick.runner import run_tick
from tests.analysis.fakes import ScriptedProvider
from tests.db.publish_support import NOW
from tests.db.test_tick import config, make_worker
from tests.publish.fakes import FakeRasterizer

Sessions = sessionmaker[Session]


def test_the_lines_of_the_notify_stage_are_part_of_the_tick(
    sessions: Sessions, fixtures_dir: Path
) -> None:
    def told(moment: datetime) -> tuple[str, ...]:
        return ("opened 1 review issue(s)",)

    worker = make_worker(sessions, fixtures_dir, ScriptedProvider([]))
    lines = run_tick(
        worker,
        sessions,
        config(),
        repository=None,
        rasterizer=FakeRasterizer(),
        now=NOW,
        notify=told,
    )
    assert "opened 1 review issue(s)" in lines


def test_a_failing_notify_stage_is_reported_and_does_not_stop_the_tick(
    sessions: Sessions, fixtures_dir: Path
) -> None:
    def boom(moment: datetime) -> tuple[str, ...]:
        raise RuntimeError("boom")

    worker = make_worker(sessions, fixtures_dir, ScriptedProvider([]))
    lines = run_tick(
        worker,
        sessions,
        config(),
        repository=None,
        rasterizer=FakeRasterizer(),
        now=NOW,
        notify=boom,
    )
    assert "notifying about posts to review failed: RuntimeError: boom" in lines
