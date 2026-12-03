import re
from dataclasses import dataclass

LANGUAGE_BY_EXTENSION: dict[str, str] = {
    "c": "c",
    "cpp": "cpp",
    "cs": "csharp",
    "dart": "dart",
    "go": "go",
    "java": "java",
    "js": "javascript",
    "kt": "kotlin",
    "php": "php",
    "py": "python",
    "rb": "ruby",
    "rs": "rust",
    "scala": "scala",
    "swift": "swift",
    "ts": "typescript",
}

_SOLUTION_PATH = re.compile(
    r"^(?P<folder>(?P<number>\d{4,})-(?P<slug>[a-z0-9]+(?:-[a-z0-9]+)*))"
    r"/(?P=folder)\.(?P<extension>[A-Za-z0-9]+)$"
)


@dataclass(frozen=True)
class SolutionPath:
    folder: str
    number: int
    slug: str
    language: str


def parse_solution_path(path: str) -> SolutionPath | None:
    """Recognise a LeetHub solution file such as 0001-two-sum/0001-two-sum.cs.

    Anything else, including READMEs, nested paths and unknown extensions, returns None.
    """
    match = _SOLUTION_PATH.match(path)
    if match is None:
        return None
    language = LANGUAGE_BY_EXTENSION.get(match["extension"].lower())
    if language is None:
        return None
    return SolutionPath(
        folder=match["folder"],
        number=int(match["number"]),
        slug=match["slug"],
        language=language,
    )
