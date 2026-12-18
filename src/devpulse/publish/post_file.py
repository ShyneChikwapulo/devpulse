import json
import re
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import quote

from devpulse.analysis.schema import AnalysisResult
from devpulse.core.events import SolutionEvent
from devpulse.core.note import owner_note

FEED_DIR = "src/content/feed"
IMAGE_DIR = "public/feed"
IMAGE_URL_PREFIX = "/feed"
LEETCODE_PREFIX = "https://leetcode.com/"

LANGUAGE_NAMES = {
    "bash": "Bash",
    "c": "C",
    "cpp": "C++",
    "csharp": "C#",
    "dart": "Dart",
    "elixir": "Elixir",
    "erlang": "Erlang",
    "go": "Go",
    "golang": "Go",
    "java": "Java",
    "javascript": "JavaScript",
    "kotlin": "Kotlin",
    "mysql": "MySQL",
    "php": "PHP",
    "python": "Python",
    "python3": "Python",
    "racket": "Racket",
    "ruby": "Ruby",
    "rust": "Rust",
    "scala": "Scala",
    "sql": "SQL",
    "swift": "Swift",
    "typescript": "TypeScript",
}

_CODE_SPAN = re.compile(r"(`[^`\n]*`)")
_UNSAFE_IN_URL = re.compile(r'[\s()<>"`]')


@dataclass(frozen=True)
class PostPaths:
    """Where a post's files go in the portfolio repository, relative to its root."""

    markdown: str
    images: tuple[str, ...]


def language_name(language: str) -> str:
    return LANGUAGE_NAMES.get(language.lower()) or language.capitalize()


def tags_for(event: SolutionEvent) -> list[str]:
    """LeetCode, the language, then the problem's topics, without case-insensitive repeats."""
    tags: list[str] = []
    seen: set[str] = set()
    for raw in ("LeetCode", language_name(event.submission.language), *event.problem.topics):
        tag = " ".join(raw.split())
        if tag and tag.casefold() not in seen:
            seen.add(tag.casefold())
            tags.append(tag)
    return tags


def neutralise_html(text: str) -> str:
    """Stop text from becoming markup: every < outside inline code becomes &lt;.

    The portfolio renders HTML inside markdown, and the text of a post comes from a model or
    from a person typing quickly. Inline code is literal in markdown, so it is left alone.
    """
    parts = _CODE_SPAN.split(text)
    return "".join(
        part if index % 2 else part.replace("<", "&lt;") for index, part in enumerate(parts)
    )


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _quote(text: str) -> str:
    """A string that is valid in both JSON and YAML, so no character can break the frontmatter."""
    return json.dumps(" ".join(text.split()), ensure_ascii=False)


def _code(text: str) -> str:
    cleaned = " ".join(text.replace("`", "").split())
    return f"`{cleaned}`" if cleaned else "unknown"


def _safe_url(url: str) -> bool:
    return url.startswith(LEETCODE_PREFIX) and _UNSAFE_IN_URL.search(url) is None


def _require_aware(moment: datetime) -> None:
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("the publication time must include a timezone")


def _stem(event: SolutionEvent) -> str:
    problem = event.problem
    language = _slug(event.submission.language)
    return f"leetcode-{problem.number:04d}-{_slug(problem.slug)}-{language}"


def plan_paths(event: SolutionEvent, published_at: datetime, pages: int) -> PostPaths:
    """The files of a post. Image names carry no date, so a revised card overwrites its images."""
    _require_aware(published_at)
    if pages < 1:
        raise ValueError("a post has at least one card")
    stem = _stem(event)
    day = published_at.strftime("%Y-%m-%d")
    return PostPaths(
        markdown=f"{FEED_DIR}/{day}-{stem}.md",
        images=tuple(f"{IMAGE_DIR}/{stem}-{number}.webp" for number in range(1, pages + 1)),
    )


def _image_url(path: str) -> str:
    return f"{IMAGE_URL_PREFIX}/{path.rsplit('/', 1)[-1]}"


def render_post(
    event: SolutionEvent, result: AnalysisResult, published_at: datetime, pages: int
) -> str:
    """The markdown file of a post in the portfolio's format: frontmatter, then plain markdown."""
    paths = plan_paths(event, published_at, pages)
    urls = [_image_url(path) for path in paths.images]
    problem = event.problem
    language = language_name(event.submission.language)
    alt = f"Code card for LeetCode {problem.number}, {problem.title}, solved in {language}"
    front = [
        "---",
        f"date: {published_at.isoformat(timespec='seconds')}",
        f"title: {_quote(f'LeetCode {problem.number}: {problem.title}')}",
        f"tags: {json.dumps(tags_for(event), ensure_ascii=False)}",
        f"image: {_quote(urls[0])}",
        f"imageAlt: {_quote(alt)}",
        "---",
    ]
    blocks = [
        f"![Code, page {number} of {len(urls)}]({url})"
        for number, url in enumerate(urls[1:], start=2)
    ]
    blocks.append(neutralise_html(result.caption.strip()))
    note = owner_note(event.submission.code)
    if note:
        blocks.append(neutralise_html(f"**My note:** {note}"))
    blocks += [
        neutralise_html(result.approach.strip()),
        f"**Time** {_code(result.time_complexity.big_o)} · "
        f"**Space** {_code(result.space_complexity.big_o)}",
    ]
    provenance = event.provenance
    source = (
        f"https://github.com/{provenance.repository}/blob/{provenance.commit_sha}/"
        f"{quote(provenance.path, safe='/')}"
    )
    links = [f"[Solution on GitHub]({source})"]
    if _safe_url(problem.url):
        links.insert(0, f"[Problem on LeetCode]({problem.url})")
    blocks.append(" · ".join(links))
    return "\n".join(front) + "\n\n" + "\n\n".join(blocks) + "\n"
