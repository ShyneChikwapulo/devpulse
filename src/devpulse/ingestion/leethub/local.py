from pathlib import Path


class DirectoryReader:
    """Reads files from a local checkout. The ref is ignored: the working tree is the source."""

    def __init__(self, root: Path) -> None:
        self._root = root.resolve()

    def read_text(self, path: str, ref: str) -> str:
        target = (self._root / path).resolve()
        if not target.is_relative_to(self._root) or not target.is_file():
            raise FileNotFoundError(path)
        return target.read_text(encoding="utf-8")
