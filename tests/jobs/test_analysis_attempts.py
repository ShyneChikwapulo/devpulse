from devpulse.jobs.kinds import ANALYSE_MAX_ATTEMPTS
from devpulse.jobs.queue import backoff_seconds

FOUR_HOURS = 4 * 3600


def test_a_busy_provider_is_waited_for_at_least_four_hours() -> None:
    waited = sum(backoff_seconds(attempt) for attempt in range(1, ANALYSE_MAX_ATTEMPTS))
    assert waited >= FOUR_HOURS
