from collections.abc import Callable
from pathlib import Path

import pytest


@pytest.fixture
def fixtures_dir() -> Path:
    return Path(__file__).parent / "fixtures"


@pytest.fixture
def read_solution(fixtures_dir: Path) -> Callable[[str], str]:
    def read(folder: str) -> str:
        return (fixtures_dir / "leethub" / folder / f"{folder}.cs").read_text(encoding="utf-8")

    return read
