from collections.abc import Callable, Sequence
from pathlib import Path

import pytest

from devpulse.render.png import ChromeCliRasterizer, RasterError


def first_command(tmp_path: Path) -> list[str]:
    """The command Chrome would be started with. The fake runner returns nothing, so it stops."""
    calls: list[list[str]] = []

    def runner(command: Sequence[str], ready: Callable[[str], bool]) -> str:
        calls.append(list(command))
        return ""

    rasterizer = ChromeCliRasterizer(executable=Path("/usr/bin/true"), runner=runner)
    with pytest.raises(RasterError):
        rasterizer.rasterize("<html></html>", tmp_path / "card.png")
    return calls[0]


def test_the_sandbox_is_switched_off_only_when_asked(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("DEVPULSE_CHROME_NO_SANDBOX", raising=False)
    assert "--no-sandbox" not in first_command(tmp_path)
    monkeypatch.setenv("DEVPULSE_CHROME_NO_SANDBOX", "0")
    assert "--no-sandbox" not in first_command(tmp_path)
    monkeypatch.setenv("DEVPULSE_CHROME_NO_SANDBOX", "1")
    assert "--no-sandbox" in first_command(tmp_path)


def test_the_other_flags_are_the_same_either_way(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("DEVPULSE_CHROME_NO_SANDBOX", raising=False)
    plain = first_command(tmp_path)
    monkeypatch.setenv("DEVPULSE_CHROME_NO_SANDBOX", "1")
    with_switch = [flag for flag in first_command(tmp_path) if flag != "--no-sandbox"]
    assert [flag for flag in plain if not flag.startswith(("--user-data-dir", "file://"))] == [
        flag for flag in with_switch if not flag.startswith(("--user-data-dir", "file://"))
    ]
    assert "--headless=new" in plain
    assert any(flag.startswith("--window-size=") for flag in plain)
