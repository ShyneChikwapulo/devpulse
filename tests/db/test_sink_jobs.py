from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy.orm import Session, sessionmaker

from devpulse.db.models import JobStatus
from devpulse.jobs.kinds import PROCESS_DELIVERY
from devpulse.service.app import Receipt
from devpulse.service.sinks import DatabaseSink
from tests.db.support import all_jobs
from tests.db.test_sink import delivery, stored_rows

Sessions = sessionmaker[Session]


def test_a_stored_delivery_queues_its_processing(sessions: Sessions) -> None:
    DatabaseSink(sessions, "owner-1").accept(delivery("d-1"))
    (job,) = all_jobs(sessions)
    assert job.kind == PROCESS_DELIVERY
    assert job.payload == {"delivery_id": "d-1"}
    assert job.dedupe_key == "d-1"
    assert job.owner_id == "owner-1"
    assert job.status == JobStatus.QUEUED


def test_a_repeated_delivery_queues_nothing_more(sessions: Sessions) -> None:
    sink = DatabaseSink(sessions, "owner-1")
    assert sink.accept(delivery("d-1")) is Receipt.STORED
    assert sink.accept(delivery("d-1")) is Receipt.DUPLICATE
    assert len(all_jobs(sessions)) == 1


def test_a_queue_failure_stores_no_delivery(
    sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*args: object, **kwargs: object) -> int | None:
        raise RuntimeError("queue down")

    monkeypatch.setattr("devpulse.service.sinks.enqueue", broken)
    with pytest.raises(RuntimeError, match="queue down"):
        DatabaseSink(sessions, "owner-1").accept(delivery("d-1"))
    assert stored_rows(sessions) == []
    assert all_jobs(sessions) == []


def test_simultaneous_deliveries_queue_one_job(sessions: Sessions) -> None:
    sink = DatabaseSink(sessions, "owner-1")
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda _: sink.accept(delivery("race")), range(8)))
    assert len(stored_rows(sessions)) == 1
    assert len(all_jobs(sessions)) == 1
