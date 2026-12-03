from collections.abc import Callable
from datetime import UTC, datetime

import pytest

from devpulse.core.events import Difficulty, Problem, Provenance, SolutionEvent, Submission

DEFAULT_CODE = "public class Solution {\n    public int Run() {\n        return 1;\n    }\n}"


def _make_event(
    code: str = DEFAULT_CODE,
    title: str = "Two Sum",
    difficulty: Difficulty | None = Difficulty.EASY,
    language: str = "csharp",
) -> SolutionEvent:
    return SolutionEvent(
        source="leethub-github",
        source_event_id="delivery-1",
        occurred_at=datetime(2026, 10, 17, 17, 30, 58, tzinfo=UTC),
        problem=Problem(
            number=1,
            slug="two-sum",
            title=title,
            url="https://leetcode.com/problems/two-sum",
            difficulty=difficulty,
        ),
        submission=Submission(language=language, code=code),
        provenance=Provenance(
            repository="ShyneChikwapulo/leetcode-solutions",
            commit_sha="0123456789abcdef0123456789abcdef01234567",
            path="0001-two-sum/0001-two-sum.cs",
        ),
    )


@pytest.fixture
def make_event() -> Callable[..., SolutionEvent]:
    return _make_event
