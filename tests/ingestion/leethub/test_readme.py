from pathlib import Path

import pytest

from devpulse.core.events import Difficulty
from devpulse.ingestion.leethub.readme import (
    TOPICS_END,
    TOPICS_START,
    LeetHubParseError,
    ProblemHeader,
    parse_problem_header,
    parse_topics_index,
)

LONGEST = "0003-longest-substring-without-repeating-characters"


def read_fixture(fixtures_dir: Path, relative: str) -> str:
    return (fixtures_dir / "leethub" / relative).read_text(encoding="utf-8")


def test_parses_the_header_of_a_real_readme(fixtures_dir: Path) -> None:
    header = parse_problem_header(read_fixture(fixtures_dir, "0001-two-sum/README.md"))
    assert header == ProblemHeader(
        number=1,
        slug="two-sum",
        title="Two Sum",
        url="https://leetcode.com/problems/two-sum",
        difficulty=Difficulty.EASY,
    )


def test_parses_a_second_real_header(fixtures_dir: Path) -> None:
    header = parse_problem_header(read_fixture(fixtures_dir, "0009-palindrome-number/README.md"))
    assert header.number == 9
    assert header.slug == "palindrome-number"
    assert header.title == "Palindrome Number"


def test_unescapes_entities_and_drops_a_trailing_slash() -> None:
    header = parse_problem_header(
        '<h2><a href="https://leetcode.com/problems/pow-x-n/">50. Pow(x, n) &amp; more</a></h2>'
        "<h3>Medium</h3><hr><p>ignored</p>"
    )
    assert header.title == "Pow(x, n) & more"
    assert header.url == "https://leetcode.com/problems/pow-x-n"
    assert header.difficulty == Difficulty.MEDIUM


@pytest.mark.parametrize(
    "readme",
    [
        "",
        "# Two Sum",
        '<h2><a href="https://example.com/problems/x">1. X</a></h2><h3>Easy</h3>',
        '<h2><a href="https://leetcode.com/problems/x">1. X</a></h2><h3>Impossible</h3>',
    ],
)
def test_rejects_anything_that_is_not_a_leethub_header(readme: str) -> None:
    with pytest.raises(LeetHubParseError):
        parse_problem_header(readme)


def test_reads_topics_from_the_real_index(fixtures_dir: Path) -> None:
    index = parse_topics_index(read_fixture(fixtures_dir, "root-README.md"))
    assert set(index) == {
        "0001-two-sum",
        "0002-add-two-numbers",
        LONGEST,
        "0009-palindrome-number",
    }
    assert index["0001-two-sum"] == ("Array", "Hash Table")
    assert index[LONGEST] == ("Hash Table", "String", "Sliding Window")
    assert "Math" in index["0009-palindrome-number"]


def test_missing_topics_block_gives_an_empty_index() -> None:
    assert parse_topics_index("# leetcode-solutions\n") == {}


def test_only_the_marked_block_is_read() -> None:
    readme = (
        "## Outside\n| [0099-x](u) | Easy |\n"
        f"{TOPICS_START}\n## Array\n| [0001-two-sum](u) | Easy |\n{TOPICS_END}\n"
        "## After\n| [0098-y](u) | Easy |\n"
    )
    assert parse_topics_index(readme) == {"0001-two-sum": ("Array",)}


def test_a_missing_end_marker_reads_to_the_end() -> None:
    readme = f"{TOPICS_START}\n## Array\n| [0001-two-sum](u) | Easy |\n"
    assert parse_topics_index(readme) == {"0001-two-sum": ("Array",)}
