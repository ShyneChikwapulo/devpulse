from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from devpulse.db.models import WebhookDelivery
from devpulse.jobs.kinds import PROCESS_DELIVERY
from devpulse.jobs.queue import enqueue
from devpulse.service.app import Delivery, Receipt


class DatabaseSink:
    """Stores each delivery once and queues its processing in the same transaction.

    A repeat of a stored delivery changes nothing. If the job cannot be queued, the delivery
    is not stored either, so GitHub's redelivery starts again cleanly.
    """

    def __init__(self, sessions: sessionmaker[Session], owner_id: str) -> None:
        self._sessions = sessions
        self._owner_id = owner_id

    def accept(self, delivery: Delivery) -> Receipt:
        statement = (
            insert(WebhookDelivery)
            .values(
                delivery_id=delivery.delivery_id,
                owner_id=self._owner_id,
                event=delivery.event,
                payload=delivery.payload,
            )
            .on_conflict_do_nothing(index_elements=["delivery_id"])
            .returning(WebhookDelivery.delivery_id)
        )
        with self._sessions.begin() as session:
            stored = session.execute(statement).scalar_one_or_none()
            if stored is not None:
                enqueue(
                    session,
                    owner_id=self._owner_id,
                    kind=PROCESS_DELIVERY,
                    payload={"delivery_id": delivery.delivery_id},
                    dedupe_key=delivery.delivery_id,
                )
        return Receipt.STORED if stored is not None else Receipt.DUPLICATE
