import logging
import re
from collections.abc import Sequence

_LINK = re.compile(r"https?://[^\s)>\]\"']+")


class Redactor:
    """Removes links and chosen names from text, so that a public log does not show them.

    Links go first, so that a link which contains a hidden name is replaced as a whole. A
    redactor that is not enabled returns text unchanged, and empty names are ignored.
    """

    def __init__(self, *, enabled: bool, hidden: Sequence[str]) -> None:
        self.enabled = enabled
        self._hidden = tuple(item for item in hidden if item)

    def __call__(self, text: str) -> str:
        if not self.enabled:
            return text
        text = _LINK.sub("[link hidden]", text)
        for item in self._hidden:
            text = text.replace(item, "[hidden]")
        return text


class _HidingFormatter(logging.Formatter):
    """Formats a record as the handler normally would, then redacts the whole result."""

    def __init__(self, inner: logging.Formatter | None, redactor: Redactor) -> None:
        super().__init__()
        self.inner = inner or logging.Formatter()
        self.redactor = redactor

    def format(self, record: logging.LogRecord) -> str:
        return self.redactor(self.inner.format(record))


def install_log_redaction(redactor: Redactor, logger: logging.Logger | None = None) -> None:
    """Redact everything a logger's handlers write, tracebacks included.

    Installing again replaces the redactor and does not stack another one. Nothing happens
    when the redactor is not enabled.
    """
    if not redactor.enabled:
        return
    for handler in (logger or logging.getLogger()).handlers:
        if isinstance(handler.formatter, _HidingFormatter):
            handler.formatter.redactor = redactor
        else:
            handler.setFormatter(_HidingFormatter(handler.formatter, redactor))
