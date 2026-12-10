from datetime import timedelta

from sqlalchemy.orm import Session, sessionmaker

from devpulse.jobs.kinds import ANALYSE_POST
from devpulse.posts.analysis_store import queue_pending_analyses
from tests.db.analysis_support import create_post
from tests.db.support import all_jobs, run_sql

Sessions = sessionmaker[Session]
COOLDOWN = timedelta(minutes=30)


def queue(sessions: Sessions, cooldown: timedelta | None = None) -> int:
    with sessions.begin() as session:
        return queue_pending_analyses(session, "owner-1", cooldown=cooldown)


def test_a_job_that_just_died_is_not_queued_again_inside_the_cooldown(sessions: Sessions) -> None:
    create_post(sessions)
    assert queue(sessions, COOLDOWN) == 1
    run_sql(sessions, "UPDATE jobs SET status = 'dead', updated_at = now()")
    assert queue(sessions, COOLDOWN) == 0
    assert len(all_jobs(sessions)) == 1


def test_a_job_that_died_long_ago_is_queued_again(sessions: Sessions) -> None:
    create_post(sessions)
    queue(sessions, COOLDOWN)
    run_sql(sessions, "UPDATE jobs SET status = 'dead', updated_at = now() - interval '31 minutes'")
    assert queue(sessions, COOLDOWN) == 1
    jobs = all_jobs(sessions)
    assert [job.kind for job in jobs] == [ANALYSE_POST, ANALYSE_POST]


def test_without_a_cooldown_a_dead_job_is_queued_again_at_once(sessions: Sessions) -> None:
    create_post(sessions)
    queue(sessions)
    run_sql(sessions, "UPDATE jobs SET status = 'dead', updated_at = now()")
    assert queue(sessions) == 1


def test_a_job_that_is_waiting_or_running_is_never_duplicated(sessions: Sessions) -> None:
    create_post(sessions)
    assert queue(sessions, COOLDOWN) == 1
    run_sql(sessions, "UPDATE jobs SET updated_at = now() - interval '5 hours'")
    assert queue(sessions, COOLDOWN) == 0
    run_sql(sessions, "UPDATE jobs SET status = 'running'")
    assert queue(sessions, COOLDOWN) == 0
