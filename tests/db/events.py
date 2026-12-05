from datetime import UTC, datetime
from pathlib import Path

from devpulse.core.events import Difficulty, Problem, Provenance, SolutionEvent, Submission

DEFAULT_TIME = datetime(2026, 10, 17, 17, 30, 58, tzinfo=UTC)


def make_event(
    *,
    code: str = "public class Solution {\n}",
    number: int = 1,
    slug: str = "two-sum",
    language: str = "csharp",
    occurred_at: datetime | None = None,
) -> SolutionEvent:
    return SolutionEvent(
        source="leethub-github",
        source_event_id="delivery-1",
        occurred_at=occurred_at or DEFAULT_TIME,
        problem=Problem(
            number=number,
            slug=slug,
            title="Two Sum",
            url=f"https://leetcode.com/problems/{slug}",
            difficulty=Difficulty.EASY,
            topics=("Array", "Hash Table"),
        ),
        submission=Submission(language=language, code=code),
        provenance=Provenance(
            repository="ShyneChikwapulo/leetcode-solutions",
            commit_sha="0123456789abcdef0123456789abcdef01234567",
            path=f"{number:04d}-{slug}/{number:04d}-{slug}.cs",
        ),
    )


def leethub_files(fixtures_dir: Path) -> dict[str, str]:
    """Repository files for the two real folders in the fixtures, keyed by repository path."""
    root = fixtures_dir / "leethub"
    result = {"README.md": (root / "root-README.md").read_text(encoding="utf-8")}
    for folder in ("0001-two-sum", "0009-palindrome-number"):
        for name in ("README.md", f"{folder}.cs"):
            result[f"{folder}/{name}"] = (root / folder / name).read_text(encoding="utf-8")
    return result
