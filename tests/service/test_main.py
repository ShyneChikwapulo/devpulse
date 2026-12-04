import logging

import pytest
from fastapi.testclient import TestClient

from devpulse.service.app import LoggingSink
from devpulse.service.main import application, build_sink
from devpulse.service.settings import Settings
from devpulse.service.sinks import DatabaseSink
from tests.service.support import SECRET

UNUSED_URL = "postgresql+psycopg://devpulse@127.0.0.1:1/unused"


def test_the_factory_builds_the_app_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEVPULSE_GITHUB_WEBHOOK_SECRET", SECRET)
    assert TestClient(application()).get("/health").status_code == 200


def test_without_a_database_deliveries_are_only_logged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING, logger="devpulse.service")
    monkeypatch.setenv("DEVPULSE_GITHUB_WEBHOOK_SECRET", SECRET)
    assert isinstance(build_sink(Settings()), LoggingSink)
    assert "no database is configured" in caplog.text


def test_with_a_database_url_deliveries_are_stored(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVPULSE_GITHUB_WEBHOOK_SECRET", SECRET)
    monkeypatch.setenv("DEVPULSE_DATABASE_URL", UNUSED_URL)
    assert isinstance(build_sink(Settings()), DatabaseSink)
    assert isinstance(application().state.sink, DatabaseSink)
