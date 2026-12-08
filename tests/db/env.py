import os
from pathlib import Path

import pytest


def isolate_worker_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, database_url: str
) -> None:
    """Run the worker command in an empty directory with no DEVPULSE_ settings of its own.

    Variables from the developer's own shell, such as a chosen analysis provider, must not change
    what a test does. Only the test database settings are kept.
    """
    for name in [name for name in os.environ if name.startswith("DEVPULSE_")]:
        if not name.startswith("DEVPULSE_TEST_"):
            monkeypatch.delenv(name)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DEVPULSE_DATABASE_URL", database_url)
