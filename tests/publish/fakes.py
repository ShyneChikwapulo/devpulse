from pathlib import Path

from PIL import Image


class FakeRasterizer:
    """Writes a card-sized PNG without a browser, or fails the way a browser can."""

    def __init__(self, *, error: Exception | None = None, content: bytes | None = None) -> None:
        self.calls: list[str] = []
        self._error = error
        self._content = content

    def rasterize(self, html: str, destination: Path) -> None:
        self.calls.append(html)
        if self._error is not None:
            raise self._error
        destination.parent.mkdir(parents=True, exist_ok=True)
        if self._content is not None:
            destination.write_bytes(self._content)
            return
        Image.new("RGB", (2160, 2700), (250, 230, 120)).save(destination, "PNG")
