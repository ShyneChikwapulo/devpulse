from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from devpulse.db.models import JobStatus
from devpulse.jobs.queue import MAX_ERROR_CHARS, claim_next, complete, enqueue, fail, recover_stale
from tests.db.support import add_job, all_jobs, get_job, run_sql

Sessions = sessionmaker[Session]


def test_a_new_job_is_queued_and_due_now(sessions: Sessions) -> None:
    job = get_job(sessions, add_job(sessions, payload={"delivery_id": "d-1"}))
    assert job.status == JobStatus.QUEUED
    assert job.attempts == 0
    assert job.max_attempts == 5
    assert job.payload == {"delivery_id": "d-1"}
    assert job.locked_by is None
    assert job.finished_at is None
    assert abs(datetime.now(UTC) - job.run_after) < timedelta(minutes=1)


def test_the_same_kind_and_dedupe_key_is_stored_once(sessions: Sessions) -> None:
    add_job(sessions, dedupe_key="same")
    with sessions.begin() as session:
        second = enqueue(session, owner_id="owner-1", kind="demo", payload={}, dedupe_key="same")
    assert second is None
    assert len(all_jobs(sessions)) == 1


def test_the_same_dedupe_key_under_another_kind_is_a_different_job(sessions: Sessions) -> None:
    add_job(sessions, kind="one", dedupe_key="same")
    add_job(sessions, kind="two", dedupe_key="same")
    assert len(all_jobs(sessions)) == 2


def test_jobs_without_a_dedupe_key_are_never_merged(sessions: Sessions) -> None:
    add_job(sessions)
    add_job(sessions)
    assert len(all_jobs(sessions)) == 2


def test_a_delayed_job_is_not_claimable_yet(sessions: Sessions) -> None:
    with sessions.begin() as session:
        enqueue(session, owner_id="owner-1", kind="demo", payload={}, delay=timedelta(hours=1))
    assert claim_next(sessions, "w1") is None


def test_a_max_attempts_below_one_is_refused(sessions: Sessions) -> None:
    with sessions.begin() as session, pytest.raises(ValueError, match="max_attempts"):
        enqueue(session, owner_id="owner-1", kind="demo", payload={}, max_attempts=0)


def test_claiming_marks_the_job_running_for_that_worker(sessions: Sessions) -> None:
    job_id = add_job(sessions, payload={"n": 1})
    claimed = claim_next(sessions, "w1")
    assert claimed is not None
    assert (claimed.id, claimed.kind, claimed.payload, claimed.attempts) == (
        job_id,
        "demo",
        {"n": 1},
        1,
    )
    assert claimed.owner_id == "owner-1"
    job = get_job(sessions, job_id)
    assert job.status == JobStatus.RUNNING
    assert job.locked_by == "w1"
    assert job.locked_at is not None
    assert claim_next(sessions, "w2") is None


def test_nothing_to_claim_returns_none(sessions: Sessions) -> None:
    assert claim_next(sessions, "w1") is None


def test_the_oldest_due_job_is_claimed_first(sessions: Sessions) -> None:
    newer = add_job(sessions)
    older = add_job(sessions)
    run_sql(
        sessions, "UPDATE jobs SET run_after = now() - interval '2 hours' WHERE id = :id", id=older
    )
    run_sql(
        sessions, "UPDATE jobs SET run_after = now() - interval '1 hour' WHERE id = :id", id=newer
    )
    first = claim_next(sessions, "w1")
    second = claim_next(sessions, "w1")
    assert first is not None
    assert second is not None
    assert (first.id, second.id) == (older, newer)


def test_concurrent_workers_never_claim_the_same_job(sessions: Sessions) -> None:
    created = {add_job(sessions, payload={"n": number}) for number in range(20)}

    def drain(worker_number: int) -> list[int]:
        claimed: list[int] = []
        while (job := claim_next(sessions, f"w{worker_number}")) is not None:
            claimed.append(job.id)
        return claimed

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(drain, range(8)))
    everything = [job_id for ids in results for job_id in ids]
    assert sorted(everything) == sorted(created)


def test_completing_marks_the_job_succeeded(sessions: Sessions) -> None:
    job_id = add_job(sessions)
    claimed = claim_next(sessions, "w1")
    assert claimed is not None
    assert complete(sessions, claimed, "w1")
    job = get_job(sessions, job_id)
    assert job.status == JobStatus.SUCCEEDED
    assert job.finished_at is not None
    assert job.locked_by is None
    assert job.locked_at is None


def test_another_worker_cannot_complete_the_job(sessions: Sessions) -> None:
    job_id = add_job(sessions)
    claimed = claim_next(sessions, "w1")
    assert claimed is not None
    assert not complete(sessions, claimed, "w2")
    job = get_job(sessions, job_id)
    assert job.status == JobStatus.RUNNING
    assert job.locked_by == "w1"


def test_a_failed_attempt_is_retried_later_with_backoff(sessions: Sessions) -> None:
    job_id = add_job(sessions)
    claimed = claim_next(sessions, "w1")
    assert claimed is not None
    assert fail(sessions, claimed, "w1", "boom") == JobStatus.QUEUED
    job = get_job(sessions, job_id)
    assert job.status == JobStatus.QUEUED
    assert job.attempts == 1
    assert job.last_error == "boom"
    assert job.locked_by is None
    assert job.finished_at is None
    assert job.run_after - datetime.now(UTC) > timedelta(seconds=20)
    assert claim_next(sessions, "w1") is None


def test_the_last_attempt_makes_the_job_dead(sessions: Sessions) -> None:
    job_id = add_job(sessions, max_attempts=1)
    claimed = claim_next(sessions, "w1")
    assert claimed is not None
    assert fail(sessions, claimed, "w1", "boom") == JobStatus.DEAD
    job = get_job(sessions, job_id)
    assert job.status == JobStatus.DEAD
    assert job.finished_at is not None
    assert job.last_error == "boom"


def test_a_permanent_failure_is_dead_at_once(sessions: Sessions) -> None:
    job_id = add_job(sessions)
    claimed = claim_next(sessions, "w1")
    assert claimed is not None
    assert fail(sessions, claimed, "w1", "bad payload", permanent=True) == JobStatus.DEAD
    job = get_job(sessions, job_id)
    assert job.status == JobStatus.DEAD
    assert job.attempts == 1


def test_a_very_long_error_is_truncated(sessions: Sessions) -> None:
    job_id = add_job(sessions)
    claimed = claim_next(sessions, "w1")
    assert claimed is not None
    fail(sessions, claimed, "w1", "x" * 5000)
    assert len(get_job(sessions, job_id).last_error or "") == MAX_ERROR_CHARS


def test_a_worker_that_lost_the_job_cannot_fail_it(sessions: Sessions) -> None:
    job_id = add_job(sessions)
    claimed = claim_next(sessions, "w1")
    assert claimed is not None
    assert fail(sessions, claimed, "w2", "boom") is None
    assert get_job(sessions, job_id).status == JobStatus.RUNNING


def test_stale_jobs_are_recovered_and_fresh_ones_are_left_alone(sessions: Sessions) -> None:
    retryable = add_job(sessions)
    exhausted = add_job(sessions, max_attempts=1)
    fresh = add_job(sessions)
    for worker in ("w1", "w2", "w3"):
        assert claim_next(sessions, worker) is not None
    run_sql(
        sessions,
        "UPDATE jobs SET locked_at = now() - interval '1 hour' WHERE id IN (:a, :b)",
        a=retryable,
        b=exhausted,
    )
    assert recover_stale(sessions, timedelta(minutes=10)) == 2
    first = get_job(sessions, retryable)
    assert first.status == JobStatus.QUEUED
    assert first.locked_by is None
    assert "lost" in (first.last_error or "")
    second = get_job(sessions, exhausted)
    assert second.status == JobStatus.DEAD
    assert second.finished_at is not None
    assert get_job(sessions, fresh).status == JobStatus.RUNNING


def test_an_unknown_status_is_refused_by_the_database(sessions: Sessions) -> None:
    with pytest.raises(IntegrityError):
        run_sql(
            sessions,
            "INSERT INTO jobs (owner_id, kind, payload, status) VALUES ('o', 'k', '{}', 'bogus')",
        )
