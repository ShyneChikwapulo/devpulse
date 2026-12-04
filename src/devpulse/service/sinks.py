from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from devpulse.db.models import WebhookDelivery
from devpulse.service.app import Delivery, Receipt


class DatabaseSink:
    """Stores each delivery once. A repeat of a stored delivery changes nothing."""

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
        return Receipt.STORED if stored is not None else Receipt.DUPLICATE
