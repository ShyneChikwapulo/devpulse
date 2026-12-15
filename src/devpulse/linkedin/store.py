from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from devpulse.db.models import (
    DeliveryStatus,
    LinkedInDelivery,
    Publication,
    PublicationPost,
    PublicationStatus,
)
from devpulse.publish.errors import PublishRejected

STOPPED_BEFORE_SEND = "a run stopped before the post was sent"
STOPPED_DURING_SEND = "a run stopped while the post was being sent, so it may have been posted"


@dataclass(frozen=True)
class DeliveryRecord:
    id: int
    post_id: int
    publication_id: int
    status: str
    attempts: int
    create_started_at: datetime | None
    post_urn: str | None
    last_error: str | None


def _record(row: LinkedInDelivery) -> DeliveryRecord:
    return DeliveryRecord(
        id=row.id,
        post_id=row.post_id,
        publication_id=row.publication_id,
        status=row.status,
        attempts=row.attempts,
        create_started_at=row.create_started_at,
        post_urn=row.post_urn,
        last_error=row.last_error,
    )


def _load(
    session: Session, delivery_id: int, allowed: tuple[DeliveryStatus, ...]
) -> LinkedInDelivery:
    row = session.scalars(
        select(LinkedInDelivery).where(LinkedInDelivery.id == delivery_id).with_for_update()
    ).one_or_none()
    if row is None:
        raise PublishRejected(f"LinkedIn delivery {delivery_id} does not exist")
    if row.status not in {status.value for status in allowed}:
        wanted = " or ".join(status.value for status in allowed)
        raise PublishRejected(f"LinkedIn delivery {delivery_id} is {row.status}, not {wanted}")
    return row


def queue_deliveries(session: Session, owner_id: str, *, since: datetime) -> int:
    """Save a pending delivery for each post of a pull request merged on or after since.

    A post has one delivery for good, so running this again adds nothing. A pull request that
    was closed without merging, or merged before since, never reaches LinkedIn. Returns how many
    deliveries were added.
    """
    merged = (
        select(Publication.owner_id, PublicationPost.post_id, PublicationPost.publication_id)
        .select_from(PublicationPost)
        .join(Publication, Publication.id == PublicationPost.publication_id)
        .where(
            Publication.owner_id == owner_id,
            Publication.status == PublicationStatus.MERGED.value,
            Publication.finished_at >= since,
        )
        .order_by(PublicationPost.publication_id, PublicationPost.post_id)
    )
    statement = (
        insert(LinkedInDelivery)
        .from_select(["owner_id", "post_id", "publication_id"], merged)
        .on_conflict_do_nothing(constraint="uq_linkedin_deliveries_post")
        .returning(LinkedInDelivery.id)
    )
    return len(session.execute(statement).all())


def recover_stalled(
    session: Session, owner_id: str, *, now: datetime, older_than: timedelta
) -> tuple[int, int]:
    """Settle deliveries that a stopped run left in sending. Returns (made pending, uncertain).

    If the create call had not started, nothing can have been posted and the delivery is tried
    again. If it had started, the post may exist, so it becomes uncertain and waits for the owner.
    """
    cutoff = now - older_than
    stalled = (
        LinkedInDelivery.owner_id == owner_id,
        LinkedInDelivery.status == DeliveryStatus.SENDING.value,
        LinkedInDelivery.updated_at < cutoff,
    )
    back = session.execute(
        update(LinkedInDelivery)
        .where(*stalled, LinkedInDelivery.create_started_at.is_(None))
        .values(status=DeliveryStatus.PENDING.value, last_error=STOPPED_BEFORE_SEND, updated_at=now)
        .execution_options(synchronize_session=False)
        .returning(LinkedInDelivery.id)
    ).all()
    unsure = session.execute(
        update(LinkedInDelivery)
        .where(*stalled, LinkedInDelivery.create_started_at.is_not(None))
        .values(
            status=DeliveryStatus.UNCERTAIN.value, last_error=STOPPED_DURING_SEND, updated_at=now
        )
        .execution_options(synchronize_session=False)
        .returning(LinkedInDelivery.id)
    ).all()
    return len(back), len(unsure)


def claim_next(session: Session, owner_id: str, *, now: datetime) -> DeliveryRecord | None:
    """Take the oldest pending delivery and mark it sending. Commit before sending anything."""
    row = session.scalars(
        select(LinkedInDelivery)
        .where(
            LinkedInDelivery.owner_id == owner_id,
            LinkedInDelivery.status == DeliveryStatus.PENDING.value,
        )
        .order_by(LinkedInDelivery.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    ).first()
    if row is None:
        return None
    row.status = DeliveryStatus.SENDING.value
    row.attempts += 1
    row.create_started_at = None
    row.updated_at = now
    session.flush()
    return _record(row)


def mark_create_started(session: Session, delivery_id: int, *, now: datetime) -> None:
    """Record, before the create call is made, that a post may now exist."""
    row = _load(session, delivery_id, (DeliveryStatus.SENDING,))
    row.create_started_at = now
    row.updated_at = now


def mark_sent(session: Session, delivery_id: int, *, post_urn: str | None, now: datetime) -> None:
    row = _load(session, delivery_id, (DeliveryStatus.SENDING,))
    row.status = DeliveryStatus.SENT.value
    row.post_urn = post_urn
    row.sent_at = now
    row.last_error = None
    row.updated_at = now


def mark_pending(session: Session, delivery_id: int, *, error: str, now: datetime) -> None:
    """Nothing was created, so the delivery waits for a later tick."""
    row = _load(session, delivery_id, (DeliveryStatus.SENDING,))
    row.status = DeliveryStatus.PENDING.value
    row.create_started_at = None
    row.last_error = error
    row.updated_at = now


def mark_failed(session: Session, delivery_id: int, *, error: str, now: datetime) -> None:
    """LinkedIn clearly refused the post. It is not tried again."""
    row = _load(session, delivery_id, (DeliveryStatus.SENDING,))
    row.status = DeliveryStatus.FAILED.value
    row.last_error = error
    row.updated_at = now


def mark_uncertain(session: Session, delivery_id: int, *, error: str, now: datetime) -> None:
    """The outcome is unknown. DevPulse never retries it, the owner decides."""
    row = _load(session, delivery_id, (DeliveryStatus.SENDING,))
    row.status = DeliveryStatus.UNCERTAIN.value
    row.last_error = error
    row.updated_at = now


def resolve_uncertain(
    session: Session, owner_id: str, delivery_id: int, *, sent: bool, now: datetime
) -> None:
    """The owner looked at LinkedIn: record the post as sent, or let it be tried again."""
    row = _load(session, delivery_id, (DeliveryStatus.UNCERTAIN,))
    if row.owner_id != owner_id:
        raise PublishRejected(f"LinkedIn delivery {delivery_id} does not exist")
    if sent:
        row.status = DeliveryStatus.SENT.value
        row.sent_at = now
        row.last_error = None
    else:
        row.status = DeliveryStatus.PENDING.value
        row.create_started_at = None
    row.updated_at = now


def list_deliveries(
    session: Session, owner_id: str, statuses: Sequence[DeliveryStatus] | None = None
) -> list[DeliveryRecord]:
    query = (
        select(LinkedInDelivery)
        .where(LinkedInDelivery.owner_id == owner_id)
        .order_by(LinkedInDelivery.id)
    )
    if statuses is not None:
        query = query.where(LinkedInDelivery.status.in_([status.value for status in statuses]))
    return [_record(row) for row in session.scalars(query)]
