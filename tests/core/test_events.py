from collections.abc import Callable
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from devpulse.core.code import normalise_code
from devpulse.core.events import Difficulty, Problem, Provenance, SolutionEvent, Submission

SHA = "0123456789abcdef0123456789abcdef01234567"


def make_event(
    code: str = "public class Solution {\n}\n",
    occurred_at: datetime | None = None,
    commit_sha: str = SHA,
    slug: str = "two-sum",
) -> SolutionEvent:
    return SolutionEvent(
        source="leethub-github",
        source_event_id="delivery-1",
        occurred_at=occurred_at or datetime(2026, 10, 17, 17, 30, 58, tzinfo=UTC),
        problem=Problem(
            number=1,
            slug=slug,
            title="Two Sum",
            url="https://leetcode.com/problems/two-sum",
            difficulty=Difficulty.EASY,
            topics=("Array", "Hash Table"),
        ),
        submission=Submission(language="csharp", code=code),
        provenance=Provenance(
            repository="ShyneChikwapulo/leetcode-solutions",
            commit_sha=commit_sha,
            path="0001-two-sum/0001-two-sum.cs",
        ),
    )


def test_event_builds_with_a_stable_dedupe_key() -> None:
    event = make_event()
    assert event.problem_key == "leetcode:0001:csharp"
    assert event.dedupe_key == f"leetcode:0001:csharp:{event.content_hash}"
    assert len(event.content_hash) == 64


def test_code_is_normalised_on_the_submission() -> None:
    event = make_event(code="\r\nclass A {  \r\n}\r\n\r\n")
    assert event.submission.code == "class A {\n}"


def test_formatting_noise_does_not_change_the_dedupe_key() -> None:
    clean = make_event(code="class A {\n}")
    noisy = make_event(code="\nclass A {   \r\n}\r\n\r\n", commit_sha="f" * 40)
    assert clean.dedupe_key == noisy.dedupe_key


def test_changed_code_is_a_revision_of_the_same_problem() -> None:
    first = make_event(code="class A {\n}")
    second = make_event(code="class B {\n}")
    assert first.problem_key == second.problem_key
    assert first.dedupe_key != second.dedupe_key


@pytest.mark.parametrize("code", ["", "   ", "\n\t\n"])
def test_blank_code_is_rejected(code: str) -> None:
    with pytest.raises(ValidationError):
        make_event(code=code)


def test_naive_timestamps_are_rejected() -> None:
    with pytest.raises(ValidationError):
        make_event(occurred_at=datetime(2026, 10, 17, 17, 30, 58))


@pytest.mark.parametrize("sha", ["abc", "G" * 40, "A" * 40])
def test_commit_sha_must_be_a_lowercase_40_character_hex_string(sha: str) -> None:
    with pytest.raises(ValidationError):
        make_event(commit_sha=sha)


@pytest.mark.parametrize("slug", ["Two-Sum", "two_sum", "-two-sum", "two--sum", ""])
def test_slug_must_be_lowercase_and_hyphenated(slug: str) -> None:
    with pytest.raises(ValidationError):
        make_event(slug=slug)


def test_unknown_fields_are_rejected() -> None:
    with pytest.raises(ValidationError):
        Submission.model_validate({"language": "csharp", "code": "x", "surprise": 1})


@pytest.mark.parametrize("language", ["C#", "c++", "", "Python"])
def test_language_must_be_a_lowercase_identifier(language: str) -> None:
    with pytest.raises(ValidationError):
        Submission(language=language, code="x")


def test_event_from_a_real_leethub_solution(read_solution: Callable[[str], str]) -> None:
    raw = read_solution("0001-two-sum")
    event = make_event(code=raw)
    assert event.submission.code == normalise_code(raw)
    assert "// FIXED: Changed i++ to j++" in event.submission.code
