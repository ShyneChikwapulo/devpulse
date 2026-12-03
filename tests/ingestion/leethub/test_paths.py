import pytest

from devpulse.ingestion.leethub.paths import SolutionPath, parse_solution_path


def test_parses_a_leethub_solution_path() -> None:
    assert parse_solution_path("0001-two-sum/0001-two-sum.cs") == SolutionPath(
        folder="0001-two-sum", number=1, slug="two-sum", language="csharp"
    )


def test_extension_is_case_insensitive() -> None:
    result = parse_solution_path("0009-palindrome-number/0009-palindrome-number.PY")
    assert result is not None
    assert result.language == "python"


@pytest.mark.parametrize(
    "path",
    [
        "0001-two-sum/README.md",
        "README.md",
        "0001-two-sum/other.cs",
        "0001-two-sum/0002-add-two-numbers.cs",
        "nested/0001-two-sum/0001-two-sum.cs",
        "0001-two-sum/0001-two-sum.txt",
        "0001-two-sum/0001-two-sum",
        "1-two-sum/1-two-sum.cs",
        "0001-Two-Sum/0001-Two-Sum.cs",
    ],
)
def test_everything_else_is_ignored(path: str) -> None:
    assert parse_solution_path(path) is None
