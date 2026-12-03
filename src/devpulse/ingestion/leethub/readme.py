import html
import re
from dataclasses import dataclass

from devpulse.core.events import Difficulty

TOPICS_START = "<!---LeetCode Topics Start-->"
TOPICS_END = "<!---LeetCode Topics End-->"

_HEADER = re.compile(
    r'^\s*<h2><a href="(?P<url>https://leetcode\.com/problems/'
    r'(?P<slug>[a-z0-9]+(?:-[a-z0-9]+)*))/?">'
    r"(?P<number>\d+)\.\s*(?P<title>.+?)</a></h2>"
    r"\s*<h3>(?P<difficulty>Easy|Medium|Hard)</h3>"
)
_TOPIC_ROW = re.compile(r"^\|\s*\[(?P<folder>[^\]]+)\]\([^)]*\)\s*\|")


class LeetHubParseError(ValueError):
    """Raised when LeetHub output does not have the expected shape."""


@dataclass(frozen=True)
class ProblemHeader:
    number: int
    slug: str
    title: str
    url: str
    difficulty: Difficulty


def parse_problem_header(readme: str) -> ProblemHeader:
    """Read title, number, URL and difficulty from the first line of a problem README.

    Only the header is parsed. The problem statement that follows is never read or stored.
    """
    match = _HEADER.match(readme)
    if match is None:
        raise LeetHubParseError("problem README does not start with a LeetHub header")
    title = html.unescape(match["title"]).strip()
    if not title:
        raise LeetHubParseError("problem README header has an empty title")
    return ProblemHeader(
        number=int(match["number"]),
        slug=match["slug"],
        title=title,
        url=match["url"],
        difficulty=Difficulty(match["difficulty"]),
    )


def parse_topics_index(readme: str) -> dict[str, tuple[str, ...]]:
    """Map each problem folder to its topics, in document order, from the root README.

    Returns an empty mapping when the LeetHub topics block is missing.
    """
    start = readme.find(TOPICS_START)
    if start == -1:
        return {}
    block = readme[start + len(TOPICS_START) :]
    end = block.find(TOPICS_END)
    if end != -1:
        block = block[:end]
    topics: dict[str, list[str]] = {}
    current = ""
    for line in block.splitlines():
        stripped = line.strip()
        if stripped.startswith("## "):
            current = stripped[3:].strip()
            continue
        row = _TOPIC_ROW.match(stripped)
        if row is None or not current:
            continue
        found = topics.setdefault(row["folder"], [])
        if current not in found:
            found.append(current)
    return {folder: tuple(found) for folder, found in topics.items()}
