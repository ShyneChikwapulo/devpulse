import logging
from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from devpulse.db.models import Post, WebhookDelivery
from devpulse.ingestion.github.push import InvalidPush, parse_push
from devpulse.ingestion.leethub.builder import RepositoryReader, events_from_changes
from devpulse.jobs.kinds import ANALYSE_MAX_ATTEMPTS, ANALYSE_POST
from devpulse.jobs.queue import ClaimedJob, enqueue
from devpulse.jobs.worker import PermanentJobError
from devpulse.posts.store import RecordOutcome, record_solution

logger = logging.getLogger("devpulse.jobs.process")

ReaderFactory = Callable[[str], RepositoryReader]


class DeliveryProcessor:
    """Turns a stored push delivery into posts. Running it again for a delivery is harmless.

    Files are read from GitHub before the database transaction starts. A GitHub outage raises,
    so the job is retried. Files that cannot be parsed do not stop the other solutions of the
    push: those are stored, and the job then ends dead with the failing paths in its error.
    When queue_analysis is on, every new or revised post also gets an analysis job in the same
    transaction.
    """

    def __init__(
        self,
        sessions: sessionmaker[Session],
        reader_for: ReaderFactory,
        *,
        allowed_repository: str | None = None,
        queue_analysis: bool = False,
    ) -> None:
        self._sessions = sessions
        self._reader_for = reader_for
        self._allowed_repository = allowed_repository
        self._queue_analysis = queue_analysis

    def __call__(self, job: ClaimedJob) -> None:
        delivery_id = job.payload.get("delivery_id")
        if not isinstance(delivery_id, str) or not delivery_id:
            raise PermanentJobError("the job payload has no delivery_id")
        with self._sessions() as session:
            delivery = session.get(WebhookDelivery, delivery_id)
        if delivery is None:
            raise PermanentJobError(f"delivery {delivery_id} is not stored")
        try:
            summary = parse_push(delivery.payload)
        except InvalidPush as error:
            raise PermanentJobError(
                f"delivery {delivery_id} is not a usable push event: {error}"
            ) from error
        if summary is None:
            return
        if self._allowed_repository and summary.repository != self._allowed_repository:
            raise PermanentJobError(
                f"delivery {delivery_id} is for {summary.repository}, "
                f"not {self._allowed_repository}"
            )
        outcome = events_from_changes(
            summary.changes,
            repository=summary.repository,
            commit_sha=summary.commit_sha,
            occurred_at=summary.occurred_at,
            source_event_id=delivery_id,
            reader=self._reader_for(summary.repository),
        )
        with self._sessions.begin() as session:
            for event in outcome.events:
                result = record_solution(session, owner_id=job.owner_id, event=event)
                logger.info(
                    "post %s for %s: %s", result.post_id, event.problem_key, result.outcome.value
                )
                changed = result.outcome in (RecordOutcome.CREATED, RecordOutcome.REVISED)
                if self._queue_analysis and changed:
                    self._queue_analysis_job(session, job.owner_id, result.post_id)
        if outcome.failures:
            details = "; ".join(f"{failure.path}: {failure.reason}" for failure in outcome.failures)
            raise PermanentJobError(
                f"{len(outcome.failures)} solution(s) could not be processed: {details}"
            )

    @staticmethod
    def _queue_analysis_job(session: Session, owner_id: str, post_id: int) -> None:
        revision = session.scalar(select(Post.revision).where(Post.id == post_id))
        if revision is None:
            return
        enqueue(
            session,
            owner_id=owner_id,
            kind=ANALYSE_POST,
            payload={"post_id": post_id, "revision": revision},
            dedupe_key=f"{post_id}:{revision}",
            max_attempts=ANALYSE_MAX_ATTEMPTS,
        )
