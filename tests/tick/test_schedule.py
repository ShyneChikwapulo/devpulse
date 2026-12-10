import threading
from datetime import UTC, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from devpulse.tick.runner import publish_due, run_forever

ZONE = ZoneInfo("Africa/Johannesburg")
SAST = timezone(timedelta(hours=2))
SLOT = time(15, 30)


@pytest.mark.parametrize(
    ("moment", "due"),
    [
        (datetime(2026, 12, 9, 15, 29, 59, tzinfo=SAST), False),
        (datetime(2026, 12, 9, 15, 30, tzinfo=SAST), True),
        (datetime(2026, 12, 9, 23, 59, tzinfo=SAST), True),
        (datetime(2026, 12, 10, 0, 5, tzinfo=SAST), False),
        (datetime(2026, 12, 9, 13, 29, tzinfo=UTC), False),
        (datetime(2026, 12, 9, 13, 30, tzinfo=UTC), True),
    ],
)
def test_publishing_is_due_from_the_slot_in_the_owners_timezone(
    moment: datetime, due: bool
) -> None:
    assert publish_due(moment, ZONE, SLOT) is due


def test_the_loop_survives_a_failing_tick_and_stops_when_asked() -> None:
    stop = threading.Event()
    calls: list[int] = []

    def tick() -> tuple[str, ...]:
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("boom")
        stop.set()
        return ("something happened",)

    run_forever(tick, stop, 0.0)
    assert len(calls) == 2


def test_the_loop_does_nothing_if_it_is_already_stopped() -> None:
    stop = threading.Event()
    stop.set()
    calls: list[int] = []

    def tick() -> tuple[str, ...]:
        calls.append(1)
        return ()

    run_forever(tick, stop, 0.0)
    assert calls == []
