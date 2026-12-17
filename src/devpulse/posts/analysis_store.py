from datetime import timedelta

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from devpulse.analysis.service import AnalysisOutcome, Verdict
from devpulse.core.events import SolutionEvent
from devpulse.db.models import Analysis, Job, JobStatus, Post, PostStatus
from devpulse.jobs.kinds import ANALYSE_MAX_ATTEMPTS, ANALYSE_POST
from devpulse.jobs.queue import enqueue


def begin_analysis(session: Session, post_id: int, revision: int) -> SolutionEvent | None:
    """Claim a post for analysis and return its event, or None when there is nothing to do.

    The post must still be on this revision and be waiting (received) or already being analysed,
    which lets a job that crashed be run again. The row is locked while its state is read.
    """
    row = session.execute(
        select(Post.revision, Post.status, Post.event).where(Post.id == post_id).with_for_update()
    ).one_or_none()
    waiting = (PostStatus.RECEIVED.value, PostStatus.ANALYSING.value)
    if row is None or row.revision != revision or row.status not in waiting:
        return None
    session.execute(
        update(Post)
        .where(Post.id == post_id)
        .values(status=PostStatus.ANALYSING.value, updated_at=func.now())
        .execution_options(synchronize_session=False)
    )
    return SolutionEvent.model_validate(row.event)


def reset_analysis(session: Session, post_id: int, revision: int) -> None:
    """Return a post that was being analysed to received, for example after a failed attempt."""
    session.execute(
        update(Post)
        .where(
            Post.id == post_id,
            Post.revision == revision,
            Post.status == PostStatus.ANALYSING.value,
        )
        .values(status=PostStatus.RECEIVED.value, updated_at=func.now())
        .execution_options(synchronize_session=False)
    )


def finish_analysis(
    session: Session,
    *,
    owner_id: str,
    post_id: int,
    revision: int,
    outcome: AnalysisOutcome,
) -> bool:
    """Store an analysis and move the post to ready or needs_review.

    Returns False and stores nothing when the post has moved on, which means it was revised or
    handled in the meantime. The analysis of old code must not be attached to new code.
    """
    row = session.execute(
        select(Post.revision, Post.status).where(Post.id == post_id).with_for_update()
    ).one_or_none()
    if row is None or row.revision != revision or row.status != PostStatus.ANALYSING.value:
        return False
    usage = None
    if outcome.input_tokens is not None or outcome.output_tokens is not None:
        usage = {"input_tokens": outcome.input_tokens, "output_tokens": outcome.output_tokens}
    session.add(
        Analysis(
            owner_id=owner_id,
            post_id=post_id,
            revision=revision,
            outcome=outcome.verdict.value,
            result=outcome.result.model_dump(mode="json") if outcome.result else None,
            reasons=list(outcome.reasons),
            provider=outcome.provider,
            model=outcome.model,
            prompt_version=outcome.prompt_version,
            usage=usage,
        )
    )
    status = PostStatus.READY if outcome.verdict is Verdict.READY else PostStatus.NEEDS_REVIEW
    session.execute(
        update(Post)
        .where(Post.id == post_id)
        .values(status=status.value, updated_at=func.now())
        .execution_options(synchronize_session=False)
    )
    return True


def queue_pending_analyses(
    session: Session, owner_id: str, *, cooldown: timedelta | None = None
) -> int:
    """Queue analysis for every post still received that has no analysis job in progress.

    With a cooldown, a post whose analysis job ended less than that long ago is skipped as well,
    so a provider that keeps failing is tried again every so often and not in a tight loop.
    Returns how many jobs were queued. Calling it again right away queues nothing.
    """
    busy = Job.status.in_([JobStatus.QUEUED.value, JobStatus.RUNNING.value])
    recent = busy if cooldown is None else or_(busy, Job.updated_at >= func.now() - cooldown)
    active = {
        (payload.get("post_id"), payload.get("revision"))
        for payload in session.scalars(select(Job.payload).where(Job.kind == ANALYSE_POST, recent))
    }
    waiting = session.execute(
        select(Post.id, Post.revision)
        .where(Post.owner_id == owner_id, Post.status == PostStatus.RECEIVED.value)
        .order_by(Post.id)
    ).all()
    queued = 0
    for post in waiting:
        if (post.id, post.revision) in active:
            continue
        enqueue(
            session,
            owner_id=owner_id,
            kind=ANALYSE_POST,
            payload={"post_id": post.id, "revision": post.revision},
            max_attempts=ANALYSE_MAX_ATTEMPTS,
        )
        queued += 1
    return queued
