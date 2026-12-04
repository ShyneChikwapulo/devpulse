from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from devpulse.db.engine import create_db_engine, session_factory
from devpulse.db.models import WebhookDelivery
from devpulse.service.app import Delivery, Receipt
from devpulse.service.sinks import DatabaseSink

PAYLOAD: dict[str, Any] = {
    "ref": "refs/heads/main",
    "commits": [{"message": "Time: 2 ms (56.67%) \u00e9 \u2713"}],
    "note": None,
}


def delivery(delivery_id: str = "d-1", payload: dict[str, Any] | None = None) -> Delivery:
    return Delivery(delivery_id, "push", PAYLOAD if payload is None else payload)


def stored_rows(sessions: sessionmaker[Session]) -> list[WebhookDelivery]:
    with sessions() as session:
        return list(session.scalars(select(WebhookDelivery).order_by(WebhookDelivery.delivery_id)))


def test_a_new_delivery_is_stored_with_all_its_fields(sessions: sessionmaker[Session]) -> None:
    receipt = DatabaseSink(sessions, "owner-1").accept(delivery())
    assert receipt is Receipt.STORED
    (row,) = stored_rows(sessions)
    assert row.delivery_id == "d-1"
    assert row.owner_id == "owner-1"
    assert row.event == "push"
    assert row.payload == PAYLOAD
    assert abs(datetime.now(UTC) - row.received_at) < timedelta(minutes=1)


def test_a_repeated_delivery_changes_nothing(sessions: sessionmaker[Session]) -> None:
    sink = DatabaseSink(sessions, "owner-1")
    assert sink.accept(delivery()) is Receipt.STORED
    assert sink.accept(delivery(payload={"different": True})) is Receipt.DUPLICATE
    (row,) = stored_rows(sessions)
    assert row.payload == PAYLOAD


def test_different_deliveries_are_both_stored(sessions: sessionmaker[Session]) -> None:
    sink = DatabaseSink(sessions, "owner-1")
    assert sink.accept(delivery("d-1")) is Receipt.STORED
    assert sink.accept(delivery("d-2")) is Receipt.STORED
    assert [row.delivery_id for row in stored_rows(sessions)] == ["d-1", "d-2"]


def test_deliveries_arriving_at_the_same_moment_store_one_row(
    sessions: sessionmaker[Session],
) -> None:
    sink = DatabaseSink(sessions, "owner-1")
    with ThreadPoolExecutor(max_workers=8) as pool:
        receipts = list(pool.map(lambda _: sink.accept(delivery("race")), range(8)))
    assert receipts.count(Receipt.STORED) == 1
    assert receipts.count(Receipt.DUPLICATE) == 7
    assert len(stored_rows(sessions)) == 1


def test_an_unreachable_database_raises_so_the_endpoint_can_answer_503() -> None:
    engine = create_db_engine("postgresql+psycopg://devpulse@127.0.0.1:1/unused")
    sink = DatabaseSink(session_factory(engine), "owner-1")
    with pytest.raises(OperationalError):
        sink.accept(delivery())
