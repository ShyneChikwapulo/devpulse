from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy import case, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from devpulse.db.models import Job, JobStatus

DEFAULT_MAX_ATTEMPTS = 5
MAX_ERROR_CHARS = 2000
BACKOFF_BASE_SECONDS = 30
BACKOFF_CAP_SECONDS = 3600
_QUEUED = JobStatus.QUEUED.value
_RUNNING = JobStatus.RUNNING.value
_SUCCEEDED = JobStatus.SUCCEEDED.value
_DEAD = JobStatus.DEAD.value


@dataclass(frozen=True)
class ClaimedJob:
    id: int
    owner_id: str
    kind: str
    payload: dict[str, Any]
    attempts: int
    max_attempts: int


def backoff_seconds(attempts: int) -> int:
    """Seconds to wait before retrying a job that has failed this many times."""
    if attempts < 1:
        raise ValueError("a job has failed at least once before it is retried")
    return min(BACKOFF_BASE_SECONDS * (1 << min(attempts - 1, 20)), BACKOFF_CAP_SECONDS)


def enqueue(
    session: Session,
    *,
    owner_id: str,
    kind: str,
    payload: dict[str, Any],
    dedupe_key: str | None = None,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    delay: timedelta | None = None,
) -> int | None:
    """Add a job inside the caller's transaction and return its id.

    Returns None when a job of the same kind and dedupe key already exists. Jobs without a
    dedupe key are always added.
    """
    if max_attempts < 1:
        raise ValueError("max_attempts must be at least 1")
    values: dict[str, Any] = {
        "owner_id": owner_id,
        "kind": kind,
        "payload": payload,
        "dedupe_key": dedupe_key,
        "max_attempts": max_attempts,
    }
    if delay is not None:
        values["run_after"] = func.now() + delay
    statement = (
        insert(Job)
        .values(**values)
        .on_conflict_do_nothing(index_elements=["kind", "dedupe_key"])
        .returning(Job.id)
    )
    return session.execute(statement).scalar_one_or_none()


def claim_next(sessions: sessionmaker[Session], worker_id: str) -> ClaimedJob | None:
    """Take the oldest due job for this worker, or return None when nothing is due.

    Rows locked by other workers are skipped, so concurrent workers never claim the same job.
    """
    due = (
        select(Job.id)
        .where(Job.status == _QUEUED, Job.run_after <= func.now())
        .order_by(Job.run_after, Job.id)
        .limit(1)
        .with_for_update(skip_locked=True)
        .scalar_subquery()
    )
    statement = (
        update(Job)
        .where(Job.id == due)
        .values(
            status=_RUNNING,
            attempts=Job.attempts + 1,
            locked_at=func.now(),
            locked_by=worker_id,
            updated_at=func.now(),
        )
        .returning(Job.id, Job.owner_id, Job.kind, Job.payload, Job.attempts, Job.max_attempts)
        .execution_options(synchronize_session=False)
    )
    with sessions.begin() as session:
        row = session.execute(statement).one_or_none()
    if row is None:
        return None
    return ClaimedJob(
        id=row.id,
        owner_id=row.owner_id,
        kind=row.kind,
        payload=row.payload,
        attempts=row.attempts,
        max_attempts=row.max_attempts,
    )


def complete(sessions: sessionmaker[Session], job: ClaimedJob, worker_id: str) -> bool:
    """Mark a running job as succeeded. False means this worker no longer holds the job."""
    statement = (
        update(Job)
        .where(Job.id == job.id, Job.status == _RUNNING, Job.locked_by == worker_id)
        .values(
            status=_SUCCEEDED,
            finished_at=func.now(),
            locked_at=None,
            locked_by=None,
            updated_at=func.now(),
        )
        .returning(Job.id)
        .execution_options(synchronize_session=False)
    )
    with sessions.begin() as session:
        return session.execute(statement).scalar_one_or_none() is not None


def fail(
    sessions: sessionmaker[Session],
    job: ClaimedJob,
    worker_id: str,
    error: str,
    *,
    permanent: bool = False,
) -> JobStatus | None:
    """Record a failed attempt: retry later with backoff, or give up as dead.

    Returns the job's new status, or None when this worker no longer holds the job.
    """
    dead = permanent or job.attempts >= job.max_attempts
    values: dict[str, Any] = {
        "last_error": error[:MAX_ERROR_CHARS],
        "locked_at": None,
        "locked_by": None,
        "updated_at": func.now(),
    }
    if dead:
        values["status"] = _DEAD
        values["finished_at"] = func.now()
    else:
        values["status"] = _QUEUED
        values["run_after"] = func.now() + timedelta(seconds=backoff_seconds(job.attempts))
    statement = (
        update(Job)
        .where(Job.id == job.id, Job.status == _RUNNING, Job.locked_by == worker_id)
        .values(**values)
        .returning(Job.id)
        .execution_options(synchronize_session=False)
    )
    with sessions.begin() as session:
        updated = session.execute(statement).scalar_one_or_none()
    if updated is None:
        return None
    return JobStatus.DEAD if dead else JobStatus.QUEUED


def recover_stale(sessions: sessionmaker[Session], older_than: timedelta) -> int:
    """Return jobs whose worker went silent to the queue, or to dead when out of attempts."""
    out_of_attempts = Job.attempts >= Job.max_attempts
    statement = (
        update(Job)
        .where(Job.status == _RUNNING, Job.locked_at < func.now() - older_than)
        .values(
            status=case((out_of_attempts, _DEAD), else_=_QUEUED),
            finished_at=case((out_of_attempts, func.now()), else_=None),
            run_after=func.now(),
            locked_at=None,
            locked_by=None,
            last_error="the worker lost this job",
            updated_at=func.now(),
        )
        .execution_options(synchronize_session=False)
    )
    with sessions.begin() as session:
        return len(session.execute(statement.returning(Job.id)).all())


def postpone(
    sessions: sessionmaker[Session],
    job: ClaimedJob,
    worker_id: str,
    delay: timedelta,
    reason: str,
) -> bool:
    """Put a running job back in the queue for later without counting this attempt.

    For work that cannot proceed yet, such as a rate-limited provider. Returns False when this
    worker no longer holds the job.
    """
    statement = (
        update(Job)
        .where(Job.id == job.id, Job.status == _RUNNING, Job.locked_by == worker_id)
        .values(
            status=_QUEUED,
            attempts=func.greatest(Job.attempts - 1, 0),
            run_after=func.now() + delay,
            locked_at=None,
            locked_by=None,
            last_error=reason[:MAX_ERROR_CHARS],
            updated_at=func.now(),
        )
        .returning(Job.id)
        .execution_options(synchronize_session=False)
    )
    with sessions.begin() as session:
        return session.execute(statement).scalar_one_or_none() is not None
