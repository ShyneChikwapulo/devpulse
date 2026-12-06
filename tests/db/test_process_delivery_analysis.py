from pathlib import Path

import pytest
from sqlalchemy.orm import Session, sessionmaker

from devpulse.db.models import Job, JobStatus
from devpulse.ingestion.leethub.builder import RepositoryReader
from devpulse.jobs.handlers import DeliveryProcessor
from devpulse.jobs.kinds import ANALYSE_POST, PROCESS_DELIVERY
from devpulse.jobs.queue import ClaimedJob
from devpulse.jobs.worker import Handler, Worker
from tests.db.events import leethub_files
from tests.db.pipeline import ALLOWED, sequence_push, store_delivery, stored_posts
from tests.db.support import all_jobs
from tests.ingestion.github.payloads import SHA_SOLUTION, SOLUTION, commit, push
from tests.ingestion.leethub.test_github import FakeReader

Sessions = sessionmaker[Session]


def ignore_analysis(job: ClaimedJob) -> None:
    """Stands in for the analysis handler, which has its own tests."""


@pytest.fixture
def files(fixtures_dir: Path) -> dict[str, str]:
    return leethub_files(fixtures_dir)


def worker_for(
    sessions: Sessions, reader: RepositoryReader, *, queue_analysis: bool = True
) -> Worker:
    processor = DeliveryProcessor(
        sessions,
        lambda repository: reader,
        allowed_repository=ALLOWED,
        queue_analysis=queue_analysis,
    )
    handlers: dict[str, Handler] = {PROCESS_DELIVERY: processor, ANALYSE_POST: ignore_analysis}
    return Worker(sessions, handlers, worker_id="w1")


def analysis_jobs(sessions: Sessions) -> list[Job]:
    return [job for job in all_jobs(sessions) if job.kind == ANALYSE_POST]


def processed_deliveries(sessions: Sessions) -> int:
    return len(
        [
            job
            for job in all_jobs(sessions)
            if job.kind == PROCESS_DELIVERY and job.status == JobStatus.SUCCEEDED
        ]
    )


def test_a_new_post_gets_an_analysis_job(sessions: Sessions, files: dict[str, str]) -> None:
    store_delivery(sessions, sequence_push())
    worker_for(sessions, FakeReader(files)).run_until_idle()
    (post,) = stored_posts(sessions)
    (job,) = analysis_jobs(sessions)
    assert job.payload == {"post_id": post.id, "revision": 1}
    assert job.dedupe_key == f"{post.id}:1"
    assert job.owner_id == "owner-1"


def test_nothing_is_queued_when_analysis_is_switched_off(
    sessions: Sessions, files: dict[str, str]
) -> None:
    store_delivery(sessions, sequence_push())
    worker_for(sessions, FakeReader(files), queue_analysis=False).run_until_idle()
    assert len(stored_posts(sessions)) == 1
    assert analysis_jobs(sessions) == []


def test_an_unchanged_solution_queues_nothing_more(
    sessions: Sessions, files: dict[str, str]
) -> None:
    worker = worker_for(sessions, FakeReader(files))
    store_delivery(sessions, sequence_push(), "d-1")
    worker.run_until_idle()
    store_delivery(sessions, sequence_push(), "d-2")
    worker.run_until_idle()
    assert processed_deliveries(sessions) == 2
    assert len(analysis_jobs(sessions)) == 1
    (post,) = stored_posts(sessions)
    assert post.revision == 1


def test_a_revision_queues_a_new_analysis(sessions: Sessions, files: dict[str, str]) -> None:
    worker = worker_for(sessions, FakeReader(files))
    store_delivery(sessions, sequence_push(), "d-1")
    worker.run_until_idle()
    files[SOLUTION] = files[SOLUTION].replace("reversed", "backwards")
    later = push([commit(SHA_SOLUTION, "2026-10-18T10:00:00+02:00", modified=[SOLUTION])])
    store_delivery(sessions, later, "d-2")
    worker.run_until_idle()
    assert processed_deliveries(sessions) == 2
    (post,) = stored_posts(sessions)
    assert post.revision == 2
    keys = sorted(job.dedupe_key or "" for job in analysis_jobs(sessions))
    assert keys == [f"{post.id}:1", f"{post.id}:2"]
