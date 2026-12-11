import os
import shutil
import signal
import subprocess
import tempfile
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Protocol

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

from devpulse.render.canvas import HEIGHT_PX, SCALE, WIDTH_PX

FONTS_READY_MARKER = 'data-fonts="loaded"'
LAYOUT_OK_MARKER = 'data-layout="ok"'
LAYOUT_ERROR = "the card content does not fit the canvas, or its layout check did not run"
CHROME_TIMEOUT_SECONDS = 60.0
POLL_SECONDS = 0.2
_FONTS_READY_JS = "document.documentElement.dataset.fonts === 'loaded'"
_MAC_CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

Ready = Callable[[str], bool]
Runner = Callable[[Sequence[str], Ready], str]


class RasterError(RuntimeError):
    """Raised when a card could not be turned into a correct PNG."""


class Rasterizer(Protocol):
    def rasterize(self, html: str, destination: Path) -> None:
        """Render html to a PNG at destination."""
        ...


def png_size(path: Path) -> tuple[int, int]:
    header = path.read_bytes()[:24]
    if len(header) < 24 or not header.startswith(_PNG_SIGNATURE):
        raise RasterError(f"{path} is not a PNG file")
    return int.from_bytes(header[16:20], "big"), int.from_bytes(header[20:24], "big")


def _check_size(destination: Path) -> None:
    expected_width, expected_height = WIDTH_PX * SCALE, HEIGHT_PX * SCALE
    width, height = png_size(destination)
    if (width, height) != (expected_width, expected_height):
        raise RasterError(
            f"expected a {expected_width}x{expected_height} image but got {width}x{height}"
        )


class PlaywrightRasterizer:
    """Screenshots the card with Playwright's Chromium. Used on Linux, in CI and in Docker."""

    def rasterize(self, html: str, destination: Path) -> None:
        destination.parent.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            try:
                page = browser.new_page(
                    viewport={"width": WIDTH_PX, "height": HEIGHT_PX},
                    device_scale_factor=SCALE,
                )
                page.set_content(html, wait_until="load")
                try:
                    page.wait_for_function(_FONTS_READY_JS, timeout=5000)
                except PlaywrightTimeoutError as error:
                    raise RasterError("the bundled Fira Code fonts did not load") from error
                if page.evaluate("document.documentElement.dataset.layout") != "ok":
                    raise RasterError(LAYOUT_ERROR)
                page.screenshot(path=destination, type="png")
            finally:
                browser.close()
        _check_size(destination)


def find_chrome() -> Path:
    override = os.environ.get("DEVPULSE_CHROME")
    if override:
        path = Path(override)
        if not path.is_file():
            raise FileNotFoundError(f"DEVPULSE_CHROME points to {override}, which is not a file")
        return path
    if _MAC_CHROME.is_file():
        return _MAC_CHROME
    for name in ("google-chrome", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            return Path(found)
    raise FileNotFoundError("no Chrome or Chromium found; set DEVPULSE_CHROME to its path")


class FileReady:
    """Reports a file as finished once it exists and its size has stopped changing."""

    def __init__(self, path: Path, settle_seconds: float = 0.6) -> None:
        self._path = path
        self._settle = settle_seconds
        self._size = -1
        self._since = 0.0

    def __call__(self, _output: str) -> bool:
        size = self._path.stat().st_size if self._path.is_file() else 0
        now = time.monotonic()
        if size == 0:
            self._size = -1
            return False
        if size != self._size:
            self._size = size
            self._since = now
            return False
        return now - self._since >= self._settle


def _stop(process: "subprocess.Popen[bytes]") -> None:
    for signal_number in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(process.pid, signal_number)
        except ProcessLookupError:
            break
        try:
            process.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            continue
        time.sleep(0.2)
    process.wait()


def run_until_ready(
    command: Sequence[str], ready: Ready, timeout: float = CHROME_TIMEOUT_SECONDS
) -> str:
    """Run a command that may never exit by itself and stop it once its work is done.

    Output goes to files, not pipes, because Chrome's helper processes can keep pipes open.
    The command runs in its own process group, which is always terminated on the way out.
    Returns the captured standard output as soon as ready(output) is true or the process
    exits successfully.
    """
    with tempfile.TemporaryDirectory(prefix="devpulse-run-") as work:
        stdout_path = Path(work) / "stdout.txt"
        stderr_path = Path(work) / "stderr.txt"
        with stdout_path.open("wb") as stdout, stderr_path.open("wb") as stderr:
            process = subprocess.Popen(
                command, stdout=stdout, stderr=stderr, start_new_session=True
            )
        deadline = time.monotonic() + timeout
        try:
            while True:
                status = process.poll()
                output = stdout_path.read_text(encoding="utf-8", errors="replace")
                if status == 0 or ready(output):
                    return output
                if status is not None:
                    tail = stderr_path.read_text(encoding="utf-8", errors="replace")[-500:]
                    raise RasterError(f"Chrome exited with status {status}: {tail.strip()}")
                if time.monotonic() >= deadline:
                    raise RasterError("Chrome did not finish in time")
                time.sleep(POLL_SECONDS)
        finally:
            _stop(process)


def _dom_complete(output: str) -> bool:
    return "</html>" in output


class ChromeCliRasterizer:
    """Screenshots the card with an installed Chrome through its headless command line.

    Used on machines where Playwright cannot run, such as Intel Macs stuck on macOS 12.
    """

    def __init__(self, executable: Path | None = None, runner: Runner = run_until_ready) -> None:
        self._executable = executable
        self._runner = runner

    def rasterize(self, html: str, destination: Path) -> None:
        executable = self._executable or find_chrome()
        destination.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="devpulse-chrome-") as work:
            page = Path(work) / "card.html"
            page.write_text(html, encoding="utf-8")
            base = [
                str(executable),
                "--headless=new",
                "--disable-gpu",
                "--hide-scrollbars",
                "--no-first-run",
                "--no-default-browser-check",
                f"--user-data-dir={Path(work) / 'profile'}",
                f"--window-size={WIDTH_PX},{HEIGHT_PX}",
                "--virtual-time-budget=5000",
            ]
            if os.environ.get("DEVPULSE_CHROME_NO_SANDBOX") == "1":
                base.append("--no-sandbox")
            dom = self._runner([*base, "--dump-dom", page.as_uri()], _dom_complete)
            if FONTS_READY_MARKER not in dom:
                raise RasterError("the bundled Fira Code fonts did not load")
            if LAYOUT_OK_MARKER not in dom:
                raise RasterError(LAYOUT_ERROR)
            destination.unlink(missing_ok=True)
            self._runner(
                [
                    *base,
                    f"--force-device-scale-factor={SCALE}",
                    f"--screenshot={destination.resolve()}",
                    page.as_uri(),
                ],
                FileReady(destination),
            )
        _check_size(destination)


def get_rasterizer(name: str) -> Rasterizer:
    if name == "playwright":
        return PlaywrightRasterizer()
    if name == "chrome":
        return ChromeCliRasterizer()
    raise ValueError(f"unknown rasterizer {name!r}; choose playwright or chrome")
