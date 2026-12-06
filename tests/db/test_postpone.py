from datetime import UTC, datetime, timedelta

from sqlalchemy.orm import Session, sessionmaker

from devpulse.db.models import JobStatus
from devpulse.jobs.queue import claim_next, postpone
from devpulse.jobs.worker import PostponeJob, RunResult, Worker
from tests.db.support import add_job, get_job, make_due

Sessions = sessionmaker[Session]


def test_postponing_requeues_a_running_job_without_using_an_attempt(sessions: Sessions) -> None:
    add_job(sessions)
    claimed = claim_next(sessions, "w1")
    assert claimed is not None
    assert claimed.attempts == 1
    assert postpone(sessions, claimed, "w1", timedelta(minutes=10), "later")
    job = get_job(sessions, claimed.id)
    assert job.status == JobStatus.QUEUED
    assert job.attempts == 0
    assert job.last_error == "later"
    assert job.locked_by is None
    assert job.run_after - datetime.now(UTC) > timedelta(minutes=9)
    assert claim_next(sessions, "w2") is None


def test_another_worker_cannot_postpone_the_job(sessions: Sessions) -> None:
    job_id = add_job(sessions)
    claimed = claim_next(sessions, "w1")
    assert claimed is not None
    assert not postpone(sessions, claimed, "w2", timedelta(minutes=1), "later")
    assert get_job(sessions, job_id).status == JobStatus.RUNNING


def test_a_handler_can_postpone_forever_without_the_job_dying(sessions: Sessions) -> None:
    job_id = add_job(sessions, max_attempts=1)

    def busy(job: object) -> None:
        raise PostponeJob(timedelta(minutes=5), "busy")

    worker = Worker(sessions, {"demo": busy}, worker_id="w1")
    for _ in range(3):
        result = worker.run_once()
        assert result == RunResult(job_id, "demo", JobStatus.QUEUED)
        make_due(sessions, job_id)
    job = get_job(sessions, job_id)
    assert (job.status, job.attempts, job.last_error) == (JobStatus.QUEUED, 0, "busy")
