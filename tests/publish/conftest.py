import os
from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def isolated_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """No DEVPULSE_ setting of the developer's own, and no .env file, may change a test."""
    for variable in [name for name in os.environ if name.startswith("DEVPULSE_")]:
        monkeypatch.delenv(variable)
    monkeypatch.chdir(tmp_path)
