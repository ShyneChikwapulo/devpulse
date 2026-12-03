from collections.abc import Callable

import pytest

from devpulse.core.code import normalise_code
from devpulse.render.highlight import KINDS, highlight
from devpulse.render.theme import REFERENCE


@pytest.mark.parametrize("folder", ["0001-two-sum", "0009-palindrome-number"])
def test_every_character_of_real_solutions_survives(
    read_solution: Callable[[str], str], folder: str
) -> None:
    code = normalise_code(read_solution(folder))
    lines = highlight(code, "csharp")
    assert ["".join(token.text for token in line) for line in lines] == code.split("\n")


def test_keywords_and_class_names_are_classified() -> None:
    tokens = highlight("public class Solution {\n}", "csharp")[0]
    kinds = {token.text: token.kind for token in tokens}
    assert kinds["class"] == "keyword"
    assert kinds["Solution"] == "type"


def test_numbers_strings_and_comments_are_classified() -> None:
    lines = highlight('x = 42  # note\ns = "hi"', "python")
    kinds = {token.kind for line in lines for token in line}
    assert {"number", "comment", "string"} <= kinds


def test_blank_lines_stay_blank() -> None:
    lines = highlight("a = 1\n\nb = 2", "python")
    assert len(lines) == 3
    assert lines[1] == ()


def test_an_unknown_language_falls_back_to_plain_text() -> None:
    lines = highlight("x <= 1", "no-such-language")
    assert {token.kind for token in lines[0]} == {"plain"}
    assert "".join(token.text for token in lines[0]) == "x <= 1"


def test_the_reference_theme_has_a_colour_for_every_kind() -> None:
    assert set(REFERENCE.code_colors) == set(KINDS)
