from collections.abc import Sequence
from datetime import date

from devpulse.analysis.schema import AnalysisResult
from devpulse.core.events import SolutionEvent
from devpulse.publish.post_file import language_name, neutralise_html


def _line(text: str) -> str:
    return " ".join(text.split())


def _cost(big_o: str) -> str:
    cleaned = _line(big_o.replace("`", ""))
    return f"`{cleaned}`" if cleaned else "unknown"


def _heading(event: SolutionEvent) -> str:
    problem = event.problem
    return f"LeetCode {problem.number}: {_line(problem.title)}"


def branch_name(day: date, publication_id: int) -> str:
    """The branch of a publication. The id makes it unique, and it is stored, never recomputed."""
    return f"devpulse/{day.isoformat()}-p{publication_id}"


def commit_message(event: SolutionEvent) -> str:
    return f"feat(feed): add {_heading(event)} ({language_name(event.submission.language)})"


def pull_request_text(
    posts: Sequence[tuple[SolutionEvent, AnalysisResult]], day: date
) -> tuple[str, str]:
    """The title and the body of a pull request: a checklist, then each post in short."""
    if not posts:
        raise ValueError("a pull request needs at least one post")
    if len(posts) == 1:
        title = f"Add {_heading(posts[0][0])}"
    else:
        title = f"Add {len(posts)} LeetCode posts ({day.isoformat()})"
    lines = [
        "DevPulse prepared this pull request. Merging it publishes the posts below on the site.",
        "",
        "Before you merge:",
        "",
        "- [ ] Open the Netlify deploy preview and check that each card is sharp and readable",
        "- [ ] Check each title, caption and complexity",
        "",
    ]
    for event, result in posts:
        language = language_name(event.submission.language)
        lines += [
            f"### {_heading(event)} ({language})",
            "",
            f"**Time** {_cost(result.time_complexity.big_o)} · "
            f"**Space** {_cost(result.space_complexity.big_o)}",
            "",
            f"> {neutralise_html(_line(result.caption))}",
            "",
        ]
    return title, "\n".join(lines).rstrip("\n") + "\n"
