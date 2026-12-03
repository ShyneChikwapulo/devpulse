import hashlib


def normalise_code(source: str) -> str:
    """Return source in a stable shape for hashing and rendering.

    Line endings become LF, trailing whitespace is stripped from every line and blank lines at
    the start and end are removed. Indentation and interior blank lines are kept. Trailing spaces
    inside multi-line string literals are also stripped, which is accepted.
    """
    unified = source.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in unified.split("\n")]
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    return "\n".join(lines)


def hash_code(normalised: str) -> str:
    """Return the SHA-256 hex digest of already normalised code."""
    return hashlib.sha256(normalised.encode("utf-8")).hexdigest()
