from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from devpulse.db.models import Post, WebhookDelivery
from devpulse.jobs.kinds import PROCESS_DELIVERY
from devpulse.jobs.queue import enqueue
from devpulse.service.app import Delivery
from devpulse.service.sinks import DatabaseSink
from tests.ingestion.github.payloads import (
    PROBLEM_README,
    ROOT_README,
    SHA_README,
    SHA_SOLUTION,
    SHA_TOPICS,
    SOLUTION,
    commit,
    push,
)

STAMP = "2026-10-17T19:30:27+02:00"
ALLOWED = "ShyneChikwapulo/leetcode-solutions"
TWO_SUM = "0001-two-sum/0001-two-sum.cs"


def sequence_push() -> dict[str, Any]:
    """The three commits LeetHub writes for one solution, as one push."""
    return push(
        [
            commit(SHA_README, STAMP, added=[PROBLEM_README]),
            commit(SHA_SOLUTION, STAMP, added=[SOLUTION]),
            commit(SHA_TOPICS, STAMP, modified=[ROOT_README]),
        ]
    )


def store_delivery(
    sessions: sessionmaker[Session], payload: dict[str, Any], delivery_id: str = "d-1"
) -> None:
    """Store a delivery the way the service does, which also queues its job."""
    DatabaseSink(sessions, "owner-1").accept(Delivery(delivery_id, "push", payload))


def store_raw_delivery(
    sessions: sessionmaker[Session], delivery_id: str, payload: dict[str, Any]
) -> None:
    with sessions.begin() as session:
        session.add(
            WebhookDelivery(
                delivery_id=delivery_id, owner_id="owner-1", event="push", payload=payload
            )
        )


def queue_job_for(sessions: sessionmaker[Session], delivery_id: str) -> int:
    with sessions.begin() as session:
        job_id = enqueue(
            session,
            owner_id="owner-1",
            kind=PROCESS_DELIVERY,
            payload={"delivery_id": delivery_id},
            dedupe_key=delivery_id,
        )
    assert job_id is not None
    return job_id


def stored_posts(sessions: sessionmaker[Session]) -> list[Post]:
    with sessions() as session:
        return list(session.scalars(select(Post).order_by(Post.id)))
