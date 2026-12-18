import re

MAX_NOTE_CHARS = 300

_NOTE_LINE = re.compile(r"^\s*(?://|#|--)\s*note\s*:\s*(\S.*)$", re.IGNORECASE)


def owner_note(code: str) -> str | None:
    """The owner's own words, taken from comment lines that start with note: in the code.

    A line counts when it is a comment on its own line, written with //, # or --, and begins
    with the word note and a colon. Several lines are joined with a space. A note longer than
    MAX_NOTE_CHARS is cut at a word and ends with an ellipsis. Returns None when there is none.
    """
    parts: list[str] = []
    for line in code.split("\n"):
        match = _NOTE_LINE.match(line)
        if match:
            parts.append(" ".join(match.group(1).split()))
    text = " ".join(parts)
    if not text:
        return None
    if len(text) > MAX_NOTE_CHARS:
        cut = text[: MAX_NOTE_CHARS - 1]
        if " " in cut:
            cut = cut.rsplit(" ", 1)[0]
        text = cut.rstrip(" ,;:") + "\u2026"
    return text
