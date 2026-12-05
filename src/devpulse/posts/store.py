from dataclasses import dataclass
from enum import StrEnum

from sqlalchemy import case, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from devpulse.core.events import SolutionEvent
from devpulse.db.models import Post, PostStatus


class RecordOutcome(StrEnum):
    CREATED = "created"
    REVISED = "revised"
    UNCHANGED = "unchanged"
    OUTDATED = "outdated"


@dataclass(frozen=True)
class RecordResult:
    post_id: int
    outcome: RecordOutcome


def record_solution(session: Session, *, owner_id: str, event: SolutionEvent) -> RecordResult:
    """Record a solution in the caller's transaction, once per owner, problem and language.

    A new problem creates a post. The same code again changes nothing. Changed code is a
    revision: the revision counter goes up and the post returns to received, unless it is being
    published right now. An event older than the stored one is ignored, so late jobs cannot
    overwrite newer code. Concurrent calls for one problem are serialised by a row lock.
    """
    snapshot = event.model_dump(mode="json")
    created = session.execute(
        insert(Post)
        .values(
            owner_id=owner_id,
            problem_key=event.problem_key,
            content_hash=event.content_hash,
            source_occurred_at=event.occurred_at,
            event=snapshot,
        )
        .on_conflict_do_nothing(index_elements=["owner_id", "problem_key"])
        .returning(Post.id)
    ).scalar_one_or_none()
    if created is not None:
        return RecordResult(created, RecordOutcome.CREATED)
    current = session.execute(
        select(Post.id, Post.content_hash, Post.source_occurred_at)
        .where(Post.owner_id == owner_id, Post.problem_key == event.problem_key)
        .with_for_update()
    ).one()
    if event.occurred_at < current.source_occurred_at:
        return RecordResult(current.id, RecordOutcome.OUTDATED)
    if event.content_hash == current.content_hash:
        return RecordResult(current.id, RecordOutcome.UNCHANGED)
    session.execute(
        update(Post)
        .where(Post.id == current.id)
        .values(
            event=snapshot,
            content_hash=event.content_hash,
            source_occurred_at=event.occurred_at,
            revision=Post.revision + 1,
            status=case(
                (Post.status == PostStatus.PUBLISHING.value, Post.status),
                else_=PostStatus.RECEIVED.value,
            ),
            updated_at=func.now(),
        )
        .execution_options(synchronize_session=False)
    )
    return RecordResult(current.id, RecordOutcome.REVISED)
