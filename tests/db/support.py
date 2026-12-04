from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from devpulse.db.models import Job
from devpulse.jobs.queue import enqueue


def add_job(
    sessions: sessionmaker[Session],
    kind: str = "demo",
    payload: dict[str, Any] | None = None,
    dedupe_key: str | None = None,
    max_attempts: int = 5,
) -> int:
    with sessions.begin() as session:
        job_id = enqueue(
            session,
            owner_id="owner-1",
            kind=kind,
            payload=payload or {},
            dedupe_key=dedupe_key,
            max_attempts=max_attempts,
        )
    assert job_id is not None
    return job_id


def all_jobs(sessions: sessionmaker[Session]) -> list[Job]:
    with sessions() as session:
        return list(session.scalars(select(Job).order_by(Job.id)))


def get_job(sessions: sessionmaker[Session], job_id: int) -> Job:
    with sessions() as session:
        job = session.get(Job, job_id)
    assert job is not None
    return job


def run_sql(sessions: sessionmaker[Session], statement: str, **parameters: Any) -> None:
    with sessions.begin() as session:
        session.execute(text(statement), parameters)


def make_due(sessions: sessionmaker[Session], job_id: int) -> None:
    run_sql(
        sessions,
        "UPDATE jobs SET run_after = now() - interval '1 second' WHERE id = :id",
        id=job_id,
    )


def age_lock(sessions: sessionmaker[Session], job_id: int) -> None:
    run_sql(
        sessions, "UPDATE jobs SET locked_at = now() - interval '1 hour' WHERE id = :id", id=job_id
    )
