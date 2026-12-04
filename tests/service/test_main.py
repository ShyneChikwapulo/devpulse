import pytest
from fastapi.testclient import TestClient

from devpulse.service.main import application
from tests.service.support import SECRET


def test_the_factory_builds_the_app_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEVPULSE_GITHUB_WEBHOOK_SECRET", SECRET)
    assert TestClient(application()).get("/health").status_code == 200
