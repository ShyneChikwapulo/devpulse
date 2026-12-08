import logging
from datetime import timedelta

from sqlalchemy.orm import Session, sessionmaker

from devpulse.analysis.providers import LLMProvider, ProviderRateLimited, ProviderRejected
from devpulse.analysis.service import analyse_solution
from devpulse.jobs.queue import ClaimedJob
from devpulse.jobs.worker import PermanentJobError, PostponeJob
from devpulse.posts.analysis_store import begin_analysis, finish_analysis, reset_analysis

logger = logging.getLogger("devpulse.jobs.analyse")

MIN_POSTPONE_SECONDS = 5.0
MAX_POSTPONE_SECONDS = 26 * 3600.0
DEFAULT_POSTPONE_SECONDS = 900.0


def postpone_delay(retry_after: float | None) -> timedelta:
    """How long to wait after a rate limit, using the provider's hint when it gave one."""
    seconds = DEFAULT_POSTPONE_SECONDS if retry_after is None else retry_after
    return timedelta(seconds=min(max(seconds, MIN_POSTPONE_SECONDS), MAX_POSTPONE_SECONDS))


def _as_int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


class AnalysisProcessor:
    """Analyses one revision of one post with a provider and stores the outcome.

    The provider is called outside any database transaction. The result is only applied when the
    post is still on the revision that was analysed. A rate limit postpones the job without
    using an attempt, an unreachable provider retries with backoff, and a provider that rejects
    the request for good makes the job dead.
    """

    def __init__(
        self,
        sessions: sessionmaker[Session],
        provider: LLMProvider,
        *,
        second_opinion: bool = True,
    ) -> None:
        self._sessions = sessions
        self._provider = provider
        self._second_opinion = second_opinion

    def __call__(self, job: ClaimedJob) -> None:
        post_id = _as_int(job.payload.get("post_id"))
        revision = _as_int(job.payload.get("revision"))
        if post_id is None or revision is None:
            raise PermanentJobError("the job payload needs an integer post_id and revision")
        with self._sessions.begin() as session:
            event = begin_analysis(session, post_id, revision)
        if event is None:
            logger.info("post %s revision %s needs no analysis", post_id, revision)
            return
        try:
            outcome = analyse_solution(event, self._provider, second_opinion=self._second_opinion)
        except ProviderRateLimited as error:
            self._reset(post_id, revision)
            raise PostponeJob(
                postpone_delay(error.retry_after_seconds), f"rate limited: {error}"
            ) from error
        except ProviderRejected as error:
            self._reset(post_id, revision)
            raise PermanentJobError(f"the provider rejected the request: {error}") from error
        except Exception:
            self._reset(post_id, revision)
            raise
        with self._sessions.begin() as session:
            applied = finish_analysis(
                session,
                owner_id=job.owner_id,
                post_id=post_id,
                revision=revision,
                outcome=outcome,
            )
        if applied:
            logger.info("post %s analysed: %s", post_id, outcome.verdict.value)
        else:
            logger.info(
                "analysis of post %s revision %s is outdated and was discarded", post_id, revision
            )

    def _reset(self, post_id: int, revision: int) -> None:
        try:
            with self._sessions.begin() as session:
                reset_analysis(session, post_id, revision)
        except Exception:
            logger.exception("could not return post %s to received", post_id)
