import pytest
from pydantic import ValidationError

from devpulse.jobs.settings import WorkerSettings

URL = "postgresql+psycopg://devpulse@db-host/devpulse"


def test_the_poll_settings_have_defaults_and_are_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVPULSE_DATABASE_URL", URL)
    settings = WorkerSettings()
    assert (settings.poll_settle_seconds, settings.poll_max_commits) == (120, 50)
    monkeypatch.setenv("DEVPULSE_POLL_SETTLE_SECONDS", "0")
    monkeypatch.setenv("DEVPULSE_POLL_MAX_COMMITS", "250")
    settings = WorkerSettings()
    assert (settings.poll_settle_seconds, settings.poll_max_commits) == (0, 250)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("POLL_SETTLE_SECONDS", "-1"),
        ("POLL_SETTLE_SECONDS", "3601"),
        ("POLL_MAX_COMMITS", "0"),
        ("POLL_MAX_COMMITS", "251"),
    ],
)
def test_bad_poll_settings_are_refused(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv("DEVPULSE_DATABASE_URL", URL)
    monkeypatch.setenv(f"DEVPULSE_{name}", value)
    with pytest.raises(ValidationError):
        WorkerSettings()
