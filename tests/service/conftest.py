import os
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from devpulse.service.app import EventSink, create_app
from devpulse.service.settings import Settings
from tests.service.support import SECRET, RecordingSink


@pytest.fixture(autouse=True)
def isolated_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for variable in [name for name in os.environ if name.startswith("DEVPULSE_")]:
        monkeypatch.delenv(variable)
    monkeypatch.chdir(tmp_path)


@pytest.fixture
def sink() -> RecordingSink:
    return RecordingSink()


@pytest.fixture
def make_client(monkeypatch: pytest.MonkeyPatch, sink: RecordingSink) -> Callable[..., TestClient]:
    def make(
        *, secret: str = SECRET, sink_override: EventSink | None = None, **environment: str
    ) -> TestClient:
        monkeypatch.setenv("DEVPULSE_GITHUB_WEBHOOK_SECRET", secret)
        for key, value in environment.items():
            monkeypatch.setenv(f"DEVPULSE_{key.upper()}", value)
        return TestClient(create_app(Settings(), sink_override or sink))

    return make
