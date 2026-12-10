import logging

import pytest
from sqlalchemy.orm import Session, sessionmaker

from devpulse.analysis.providers import ProviderUnavailable
from devpulse.jobs.queue import ClaimedJob
from devpulse.jobs.worker import Worker
from devpulse.publish.errors import PublishUnavailable
from tests.db.support import add_job

Sessions = sessionmaker[Session]


class Busy(Exception):
    transient = True


def failing(error: Exception):  # type: ignore[no-untyped-def]
    def handler(job: ClaimedJob) -> None:
        raise error

    return handler


def records_of(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [record for record in caplog.records if record.name == "devpulse.jobs"]


@pytest.mark.parametrize(
    "error", [Busy("busy"), ProviderUnavailable("busy"), PublishUnavailable("busy")]
)
def test_a_transient_failure_logs_one_warning_line_without_a_traceback(
    sessions: Sessions, caplog: pytest.LogCaptureFixture, error: Exception
) -> None:
    add_job(sessions)
    worker = Worker(sessions, {"demo": failing(error)}, worker_id="w1")
    with caplog.at_level(logging.WARNING, logger="devpulse.jobs"):
        worker.run_once()
    (record,) = records_of(caplog)
    assert record.levelno == logging.WARNING
    assert record.exc_info is None
    assert "busy" in record.getMessage()
    assert "failed on attempt 1" in record.getMessage()


def test_any_other_failure_still_logs_the_traceback(
    sessions: Sessions, caplog: pytest.LogCaptureFixture
) -> None:
    add_job(sessions)
    worker = Worker(sessions, {"demo": failing(ValueError("a real bug"))}, worker_id="w1")
    with caplog.at_level(logging.WARNING, logger="devpulse.jobs"):
        worker.run_once()
    (record,) = records_of(caplog)
    assert record.levelno == logging.ERROR
    assert record.exc_info is not None
