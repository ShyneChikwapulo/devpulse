import logging
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy.orm import Session, sessionmaker

from devpulse.db.models import JobStatus
from devpulse.jobs.queue import (
    ClaimedJob,
    claim_next,
    complete,
    fail,
    postpone,
    recover_stale,
)

logger = logging.getLogger("devpulse.jobs")

Handler = Callable[[ClaimedJob], None]
DEFAULT_STALE_AFTER = timedelta(minutes=10)


class PermanentJobError(Exception):
    """Raised by a handler when retrying cannot help. The job becomes dead at once."""


class PostponeJob(Exception):
    """Raised by a handler to run the job again later without counting the attempt."""

    def __init__(self, delay: timedelta, reason: str) -> None:
        super().__init__(reason)
        self.delay = delay
        self.reason = reason


@dataclass(frozen=True)
class RunResult:
    """What happened to one job. A status of None means the worker lost the job meanwhile."""

    job_id: int
    kind: str
    status: JobStatus | None


class Worker:
    """Runs jobs one at a time. Handlers must be idempotent, because delivery is at least once."""

    def __init__(
        self,
        sessions: sessionmaker[Session],
        handlers: Mapping[str, Handler],
        *,
        worker_id: str,
        stale_after: timedelta = DEFAULT_STALE_AFTER,
    ) -> None:
        self._sessions = sessions
        self._handlers = handlers
        self._worker_id = worker_id
        self._stale_after = stale_after

    def run_once(self) -> RunResult | None:
        job = claim_next(self._sessions, self._worker_id)
        if job is None:
            return None
        status = self._execute(job)
        if status is None:
            logger.warning("worker %s lost job %s while running it", self._worker_id, job.id)
        return RunResult(job.id, job.kind, status)

    def _execute(self, job: ClaimedJob) -> JobStatus | None:
        try:
            handler = self._handlers.get(job.kind)
            if handler is None:
                raise LookupError(f"no handler for job kind {job.kind!r}")
            handler(job)
        except PermanentJobError as error:
            logger.error("job %s (%s) cannot succeed: %s", job.id, job.kind, error)
            message = f"{type(error).__name__}: {error}"
            return fail(self._sessions, job, self._worker_id, message, permanent=True)
        except PostponeJob as postponement:
            logger.warning("job %s (%s) postponed: %s", job.id, job.kind, postponement.reason)
            postponed = postpone(
                self._sessions,
                job,
                self._worker_id,
                postponement.delay,
                postponement.reason,
            )
            return JobStatus.QUEUED if postponed else None
        except Exception as error:
            if getattr(error, "transient", False):
                logger.warning(
                    "job %s (%s) failed on attempt %s: %s",
                    job.id,
                    job.kind,
                    job.attempts,
                    error,
                )
            else:
                logger.exception("job %s (%s) failed on attempt %s", job.id, job.kind, job.attempts)
            message = f"{type(error).__name__}: {error}"
            return fail(self._sessions, job, self._worker_id, message)
        return JobStatus.SUCCEEDED if complete(self._sessions, job, self._worker_id) else None

    def run_until_idle(self, max_jobs: int = 1000) -> list[RunResult]:
        recovered = recover_stale(self._sessions, self._stale_after)
        if recovered:
            logger.warning("returned %s stale jobs to the queue", recovered)
        results: list[RunResult] = []
        while len(results) < max_jobs:
            result = self.run_once()
            if result is None:
                break
            results.append(result)
        return results

    def run_forever(self, stop: threading.Event, poll_seconds: float = 2.0) -> None:
        while not stop.is_set():
            try:
                results = self.run_until_idle()
            except Exception:
                logger.exception("the worker could not reach the queue")
                results = []
            if not results:
                stop.wait(poll_seconds)
