import os
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest

from devpulse.core.events import SolutionEvent
from devpulse.render.canvas import HEIGHT_PX, SCALE, WIDTH_PX
from devpulse.render.html import render_html
from devpulse.render.png import (
    ChromeCliRasterizer,
    FileReady,
    PlaywrightRasterizer,
    RasterError,
    Ready,
    find_chrome,
    get_rasterizer,
    png_size,
    run_until_ready,
)

EXPECTED_SIZE = (WIDTH_PX * SCALE, HEIGHT_PX * SCALE)
READY_DOM = '<html lang="en" data-fonts="loaded" data-layout="ok"></html>'
OVERFLOW_DOM = '<html lang="en" data-fonts="loaded" data-layout="overflow"></html>'
UNCHECKED_DOM = '<html lang="en" data-fonts="loaded"></html>'


def fake_png(width: int, height: int) -> bytes:
    signature = b"\x89PNG\r\n\x1a\n"
    header = (13).to_bytes(4, "big") + b"IHDR"
    return signature + header + width.to_bytes(4, "big") + height.to_bytes(4, "big")


class FakeChrome:
    def __init__(self, dom: str = READY_DOM, size: tuple[int, int] = EXPECTED_SIZE) -> None:
        self.dom = dom
        self.size = size
        self.commands: list[list[str]] = []
        self.target_existed: bool | None = None

    def __call__(self, command: Sequence[str], ready: Ready) -> str:
        self.commands.append(list(command))
        for argument in command:
            if argument.startswith("--screenshot="):
                target = Path(argument.removeprefix("--screenshot="))
                self.target_existed = target.exists()
                target.write_bytes(fake_png(*self.size))
        return self.dom


def test_png_size_reads_the_header(tmp_path: Path) -> None:
    path = tmp_path / "a.png"
    path.write_bytes(fake_png(2160, 1080))
    assert png_size(path) == (2160, 1080)


def test_png_size_rejects_files_that_are_not_pngs(tmp_path: Path) -> None:
    path = tmp_path / "a.png"
    path.write_bytes(b"not a png at all, just text")
    with pytest.raises(RasterError):
        png_size(path)


def test_chrome_checks_the_page_before_taking_the_screenshot(tmp_path: Path) -> None:
    fake = FakeChrome()
    destination = tmp_path / "nested" / "card.png"
    ChromeCliRasterizer(Path("/fake/chrome"), fake).rasterize("<html></html>", destination)
    dump, screenshot = fake.commands
    assert dump[0] == "/fake/chrome"
    assert "--dump-dom" in dump
    assert "--headless=new" in dump
    assert "--headless=new" in screenshot
    assert f"--window-size={WIDTH_PX},{HEIGHT_PX}" in screenshot
    assert f"--force-device-scale-factor={SCALE}" in screenshot
    assert any(argument.startswith("--screenshot=") for argument in screenshot)
    assert destination.is_file()


def test_a_stale_screenshot_is_removed_before_chrome_runs(tmp_path: Path) -> None:
    fake = FakeChrome()
    destination = tmp_path / "card.png"
    destination.write_bytes(b"old")
    ChromeCliRasterizer(Path("/fake/chrome"), fake).rasterize("<html></html>", destination)
    assert fake.target_existed is False


def test_a_missing_font_stops_before_any_screenshot(tmp_path: Path) -> None:
    fake = FakeChrome(dom="<html lang='en'></html>")
    destination = tmp_path / "card.png"
    with pytest.raises(RasterError, match="font"):
        ChromeCliRasterizer(Path("/fake/chrome"), fake).rasterize("<html></html>", destination)
    assert len(fake.commands) == 1
    assert not destination.exists()


@pytest.mark.parametrize("dom", [OVERFLOW_DOM, UNCHECKED_DOM])
def test_content_that_does_not_fit_stops_before_any_screenshot(dom: str, tmp_path: Path) -> None:
    fake = FakeChrome(dom=dom)
    destination = tmp_path / "card.png"
    with pytest.raises(RasterError, match="fit"):
        ChromeCliRasterizer(Path("/fake/chrome"), fake).rasterize("<html></html>", destination)
    assert len(fake.commands) == 1
    assert not destination.exists()


def test_a_screenshot_of_the_wrong_size_is_rejected(tmp_path: Path) -> None:
    fake = FakeChrome(size=(WIDTH_PX, HEIGHT_PX))
    expected = f"{EXPECTED_SIZE[0]}x{EXPECTED_SIZE[1]}"
    with pytest.raises(RasterError, match=expected):
        ChromeCliRasterizer(Path("/fake/chrome"), fake).rasterize(
            "<html></html>", tmp_path / "card.png"
        )


def test_find_chrome_prefers_the_environment_override(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    chrome = tmp_path / "chrome"
    chrome.write_text("", encoding="utf-8")
    monkeypatch.setenv("DEVPULSE_CHROME", str(chrome))
    assert find_chrome() == chrome


def test_find_chrome_rejects_a_bad_override(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DEVPULSE_CHROME", str(tmp_path / "missing"))
    with pytest.raises(FileNotFoundError):
        find_chrome()


def test_rasterizers_are_chosen_by_name() -> None:
    assert isinstance(get_rasterizer("chrome"), ChromeCliRasterizer)
    assert isinstance(get_rasterizer("playwright"), PlaywrightRasterizer)
    with pytest.raises(ValueError, match="unknown rasterizer"):
        get_rasterizer("nope")


def test_a_file_is_ready_once_its_size_stops_changing(tmp_path: Path) -> None:
    path = tmp_path / "a.png"
    ready = FileReady(path, settle_seconds=0.0)
    assert not ready("")
    path.write_bytes(b"abc")
    assert not ready("")
    assert ready("")
    path.write_bytes(b"abcdef")
    assert not ready("")


def test_a_lingering_process_is_stopped_once_its_work_is_done() -> None:
    script = "import os, time; print(os.getpid(), flush=True); time.sleep(60)"
    started = time.monotonic()
    output = run_until_ready(
        [sys.executable, "-c", script], lambda text: "\n" in text, timeout=30.0
    )
    assert time.monotonic() - started < 20
    with pytest.raises(ProcessLookupError):
        os.kill(int(output.strip()), 0)


def test_a_process_that_exits_normally_returns_its_output() -> None:
    output = run_until_ready(
        [sys.executable, "-c", "print('hello')"], lambda text: False, timeout=30.0
    )
    assert output == "hello\n"


def test_a_failing_process_reports_its_error() -> None:
    script = "import sys; sys.stderr.write('boom'); sys.exit(3)"
    with pytest.raises(RasterError, match="status 3.*boom"):
        run_until_ready([sys.executable, "-c", script], lambda text: False, timeout=30.0)


def test_a_process_that_never_finishes_times_out() -> None:
    with pytest.raises(RasterError, match="in time"):
        run_until_ready(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            lambda text: False,
            timeout=1.0,
        )


@pytest.mark.render
def test_the_card_renders_to_a_png_at_twice_the_canvas(
    make_event: Callable[..., SolutionEvent], tmp_path: Path
) -> None:
    rasterizer = get_rasterizer(os.environ.get("DEVPULSE_RASTERIZER", "playwright"))
    destination = tmp_path / "card.png"
    rasterizer.rasterize(render_html(make_event()), destination)
    assert png_size(destination) == EXPECTED_SIZE
