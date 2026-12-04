import pytest

from devpulse.jobs.queue import BACKOFF_CAP_SECONDS, backoff_seconds


def test_the_wait_starts_at_thirty_seconds_and_doubles() -> None:
    assert [backoff_seconds(attempts) for attempts in (1, 2, 3, 4)] == [30, 60, 120, 240]


def test_the_wait_is_capped_at_an_hour() -> None:
    assert backoff_seconds(8) == BACKOFF_CAP_SECONDS
    assert backoff_seconds(1000) == BACKOFF_CAP_SECONDS


def test_the_wait_never_shrinks() -> None:
    waits = [backoff_seconds(attempts) for attempts in range(1, 30)]
    assert waits == sorted(waits)


@pytest.mark.parametrize("attempts", [0, -1])
def test_a_job_that_has_not_failed_has_no_backoff(attempts: int) -> None:
    with pytest.raises(ValueError, match="failed"):
        backoff_seconds(attempts)
