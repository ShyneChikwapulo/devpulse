from collections.abc import Sequence

from devpulse.render.highlight import Token, highlight
from devpulse.render.ligatures import break_ligatures


def text_of(lines: Sequence[Sequence[Token]]) -> list[str]:
    return ["".join(token.text for token in line) for line in lines]


def marked_text(line: Sequence[Token]) -> str:
    return "".join(token.text for token in line if not token.ligatures)


def test_the_risky_sequence_is_marked_and_the_text_is_unchanged() -> None:
    code = "x /= 10;"
    lines = break_ligatures(highlight(code, "csharp"))
    assert text_of(lines) == [code]
    assert marked_text(lines[0]) == "/="


def test_other_operators_keep_their_ligatures() -> None:
    lines = break_ligatures(highlight("a == b && c <= d != e", "csharp"))
    assert all(token.ligatures for token in lines[0])


def test_a_sequence_split_across_tokens_is_still_marked() -> None:
    tokens = ((Token("operator", "/"), Token("operator", "="), Token("plain", " x")),)
    result = break_ligatures(tokens)
    assert [(token.text, token.ligatures) for token in result[0]] == [
        ("/=", False),
        (" x", True),
    ]


def test_every_occurrence_in_a_line_is_marked() -> None:
    lines = break_ligatures(highlight("a /= b; c /= d;", "csharp"))
    assert marked_text(lines[0]) == "/=/="


def test_blank_lines_stay_blank() -> None:
    assert break_ligatures(((),)) == ((),)


def test_the_sequences_can_be_chosen() -> None:
    lines = break_ligatures(highlight("a != b", "csharp"), sequences=("!=",))
    assert marked_text(lines[0]) == "!="
