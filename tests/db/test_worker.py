import threading
import time

from sqlalchemy.orm import Session, sessionmaker

from devpulse.db.models import JobStatus
from devpulse.jobs.queue import ClaimedJob, claim_next
from devpulse.jobs.worker import Handler, PermanentJobError, RunResult, Worker
from tests.db.support import add_job, age_lock, get_job, make_due, run_sql

Sessions = sessionmaker[Session]


class Recorder:
    def __init__(self) -> None:
        self.seen: list[ClaimedJob] = []

    def __call__(self, job: ClaimedJob) -> None:
        self.seen.append(job)


def raising(error: Exception) -> Handler:
    def handle(job: ClaimedJob) -> None:
        raise error

    return handle


def make_worker(sessions: Sessions, handlers: dict[str, Handler]) -> Worker:
    return Worker(sessions, handlers, worker_id="w1")


def test_an_idle_worker_does_nothing(sessions: Sessions) -> None:
    assert make_worker(sessions, {}).run_once() is None


def test_a_handled_job_succeeds(sessions: Sessions) -> None:
    recorder = Recorder()
    job_id = add_job(sessions, payload={"n": 1})
    result = make_worker(sessions, {"demo": recorder}).run_once()
    assert result == RunResult(job_id, "demo", JobStatus.SUCCEEDED)
    assert [job.payload for job in recorder.seen] == [{"n": 1}]
    assert get_job(sessions, job_id).status == JobStatus.SUCCEEDED


def test_a_failing_handler_leaves_the_job_queued_for_a_retry(sessions: Sessions) -> None:
    job_id = add_job(sessions)
    result = make_worker(sessions, {"demo": raising(ValueError("boom"))}).run_once()
    assert result == RunResult(job_id, "demo", JobStatus.QUEUED)
    job = get_job(sessions, job_id)
    assert job.status == JobStatus.QUEUED
    assert job.attempts == 1
    assert job.last_error == "ValueError: boom"


def test_a_permanent_error_makes_the_job_dead_at_once(sessions: Sessions) -> None:
    job_id = add_job(sessions)
    handlers = {"demo": raising(PermanentJobError("bad payload"))}
    result = make_worker(sessions, handlers).run_once()
    assert result == RunResult(job_id, "demo", JobStatus.DEAD)
    assert get_job(sessions, job_id).last_error == "PermanentJobError: bad payload"


def test_a_job_with_no_handler_is_retried_not_lost(sessions: Sessions) -> None:
    job_id = add_job(sessions, kind="mystery")
    result = make_worker(sessions, {}).run_once()
    assert result == RunResult(job_id, "mystery", JobStatus.QUEUED)
    assert "no handler for job kind 'mystery'" in (get_job(sessions, job_id).last_error or "")


def test_a_job_that_keeps_failing_ends_up_dead(sessions: Sessions) -> None:
    job_id = add_job(sessions, max_attempts=2)
    worker = make_worker(sessions, {"demo": raising(RuntimeError("down"))})
    first = worker.run_once()
    assert first is not None
    assert first.status == JobStatus.QUEUED
    make_due(sessions, job_id)
    second = worker.run_once()
    assert second is not None
    assert second.status == JobStatus.DEAD
    assert get_job(sessions, job_id).attempts == 2


def test_running_until_idle_handles_every_due_job(sessions: Sessions) -> None:
    recorder = Recorder()
    for number in range(3):
        add_job(sessions, payload={"n": number})
    results = make_worker(sessions, {"demo": recorder}).run_until_idle()
    assert [result.status for result in results] == [JobStatus.SUCCEEDED] * 3
    assert len(recorder.seen) == 3


def test_running_until_idle_honours_the_job_limit(sessions: Sessions) -> None:
    for _ in range(3):
        add_job(sessions)
    results = make_worker(sessions, {"demo": Recorder()}).run_until_idle(max_jobs=2)
    assert len(results) == 2
    assert claim_next(sessions, "other") is not None


def test_a_job_whose_worker_vanished_is_recovered_and_run_again(sessions: Sessions) -> None:
    recorder = Recorder()
    job_id = add_job(sessions)
    assert claim_next(sessions, "crashed-worker") is not None
    age_lock(sessions, job_id)
    results = make_worker(sessions, {"demo": recorder}).run_until_idle()
    assert [result.status for result in results] == [JobStatus.SUCCEEDED]
    job = get_job(sessions, job_id)
    assert job.status == JobStatus.SUCCEEDED
    assert job.attempts == 2
    assert len(recorder.seen) == 1


def test_a_job_taken_over_while_running_reports_that_it_was_lost(sessions: Sessions) -> None:
    def steal(job: ClaimedJob) -> None:
        run_sql(sessions, "UPDATE jobs SET locked_by = 'someone-else' WHERE id = :id", id=job.id)

    job_id = add_job(sessions)
    result = make_worker(sessions, {"demo": steal}).run_once()
    assert result == RunResult(job_id, "demo", None)
    job = get_job(sessions, job_id)
    assert job.status == JobStatus.RUNNING
    assert job.locked_by == "someone-else"


def test_the_worker_loop_processes_jobs_and_stops_when_asked(sessions: Sessions) -> None:
    worker = make_worker(sessions, {"demo": Recorder()})
    stop = threading.Event()
    thread = threading.Thread(target=worker.run_forever, args=(stop, 0.05))
    thread.start()
    try:
        job_id = add_job(sessions)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if get_job(sessions, job_id).status == JobStatus.SUCCEEDED:
                break
            time.sleep(0.05)
    finally:
        stop.set()
        thread.join(timeout=10)
    assert not thread.is_alive()
    assert get_job(sessions, job_id).status == JobStatus.SUCCEEDED
