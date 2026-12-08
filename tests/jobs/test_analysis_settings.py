import pytest

from devpulse.jobs.analyse import (
    DEFAULT_POSTPONE_SECONDS,
    MAX_POSTPONE_SECONDS,
    MIN_POSTPONE_SECONDS,
    postpone_delay,
)
from devpulse.jobs.settings import WorkerSettings

URL = "postgresql+psycopg://devpulse@db-host/devpulse"


def test_analysis_is_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVPULSE_DATABASE_URL", URL)
    settings = WorkerSettings()
    assert settings.analysis_provider == "none"
    assert settings.analysis_second_opinion is True
    assert settings.owner_id == "local"


def test_the_provider_name_is_cleaned_and_the_options_are_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEVPULSE_DATABASE_URL", URL)
    monkeypatch.setenv("DEVPULSE_ANALYSIS_PROVIDER", "  Gemini ")
    monkeypatch.setenv("DEVPULSE_ANALYSIS_SECOND_OPINION", "false")
    monkeypatch.setenv("DEVPULSE_OWNER_ID", "shine")
    settings = WorkerSettings()
    assert settings.analysis_provider == "gemini"
    assert settings.analysis_second_opinion is False
    assert settings.owner_id == "shine"


@pytest.mark.parametrize(
    ("hint", "seconds"),
    [
        (None, DEFAULT_POSTPONE_SECONDS),
        (1.0, MIN_POSTPONE_SECONDS),
        (120.0, 120.0),
        (100_000.0, MAX_POSTPONE_SECONDS),
    ],
)
def test_the_wait_follows_the_hint_within_limits(hint: float | None, seconds: float) -> None:
    assert postpone_delay(hint).total_seconds() == seconds


def test_a_daily_quota_wait_is_honoured_in_full() -> None:
    assert postpone_delay(21 * 3600 + 9 * 60 + 5).total_seconds() == 76145.0
    assert MAX_POSTPONE_SECONDS >= 25 * 3600
