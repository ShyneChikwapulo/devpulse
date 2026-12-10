from datetime import date

import pytest

from devpulse.analysis.schema import AnalysisResult
from devpulse.publish.text import branch_name, commit_message, pull_request_text
from tests.analysis.golden import analysis, palindrome_code, two_sum_code
from tests.db.events import make_event

EVENT = make_event(code=two_sum_code())
OTHER = make_event(code=palindrome_code(), number=9, slug="palindrome-number")
RESULT = AnalysisResult.model_validate(analysis())
DAY = date(2026, 12, 9)


def test_a_branch_name_has_the_day_and_the_id() -> None:
    assert branch_name(DAY, 7) == "devpulse/2026-12-09-p7"


def test_a_commit_message_follows_the_conventional_format() -> None:
    assert commit_message(EVENT) == "feat(feed): add LeetCode 1: Two Sum (C#)"


def test_a_single_post_names_itself_and_comes_with_a_checklist() -> None:
    title, body = pull_request_text([(EVENT, RESULT)], DAY)
    assert title == "Add LeetCode 1: Two Sum"
    assert "- [ ] Open the Netlify deploy preview" in body
    assert "- [ ] Check each title, caption and complexity" in body
    assert "### LeetCode 1: Two Sum (C#)" in body
    assert "**Time** `O(n^2)` · **Space** `O(1)`" in body
    assert f"> {RESULT.caption}" in body
    assert body.endswith("\n") and not body.endswith("\n\n")


def test_several_posts_share_a_title_with_the_day_and_each_has_a_section() -> None:
    title, body = pull_request_text([(EVENT, RESULT), (OTHER, RESULT)], DAY)
    assert title == "Add 2 LeetCode posts (2026-12-09)"
    assert body.index("### LeetCode 1: Two Sum") < body.index("### LeetCode 9: Two Sum")


def test_text_from_a_model_cannot_add_markup_or_break_lines() -> None:
    result = RESULT.model_copy(
        update={
            "caption": "<img src=x onerror=alert(1)>\nsecond line",
            "time_complexity": RESULT.time_complexity.model_copy(update={"big_o": "O(n)`x`"}),
        }
    )
    _, body = pull_request_text([(EVENT, result)], DAY)
    assert "<img" not in body
    assert "&lt;img src=x onerror=alert(1)> second line" in body
    assert "**Time** `O(n)x` ·" in body


def test_a_title_with_line_breaks_stays_on_one_line() -> None:
    event = EVENT.model_copy(
        update={"problem": EVENT.problem.model_copy(update={"title": "Two\nSum"})}
    )
    title, body = pull_request_text([(event, RESULT)], DAY)
    assert title == "Add LeetCode 1: Two Sum"
    assert "### LeetCode 1: Two Sum (C#)" in body


def test_a_pull_request_needs_at_least_one_post() -> None:
    with pytest.raises(ValueError, match="at least one post"):
        pull_request_text([], DAY)
