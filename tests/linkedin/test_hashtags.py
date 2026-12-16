import pytest

from devpulse.linkedin.service import hashtag_line, hashtag_names


def test_the_tags_are_leetcode_the_language_two_techniques_and_coding_interview() -> None:
    assert hashtag_names("Python", ["hash-map", "array", "math"]) == [
        "LeetCode",
        "Python",
        "HashMap",
        "Array",
        "CodingInterview",
    ]


@pytest.mark.parametrize(
    ("language", "expected"), [("C#", "CSharp"), ("C++", "Cpp"), ("JavaScript", "JavaScript")]
)
def test_languages_become_readable_tags(language: str, expected: str) -> None:
    assert hashtag_names(language, []) == ["LeetCode", expected, "CodingInterview"]


def test_a_tag_that_repeats_another_is_left_out() -> None:
    assert hashtag_names("Array", ["array", "math"]) == [
        "LeetCode",
        "Array",
        "Math",
        "CodingInterview",
    ]


def test_search_names_are_written_in_capitals() -> None:
    assert hashtag_names("Go", ["bfs"]) == ["LeetCode", "Go", "BFS", "CodingInterview"]


def test_the_line_uses_the_hashtag_template_and_is_not_escaped() -> None:
    assert hashtag_line("Python", ["array"]) == (
        "{hashtag|\\#|LeetCode} {hashtag|\\#|Python} {hashtag|\\#|Array} "
        "{hashtag|\\#|CodingInterview}"
    )
