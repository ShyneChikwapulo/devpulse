from collections.abc import Callable

import pytest

from devpulse.core.code import hash_code, normalise_code


def test_converts_all_line_endings_to_lf() -> None:
    assert normalise_code("a\r\nb\rc\n") == "a\nb\nc"


def test_strips_trailing_whitespace_from_every_line() -> None:
    assert normalise_code("a  \n\tb\t\n   \nc") == "a\n\tb\n\nc"


def test_trims_blank_lines_at_the_start_and_end_only() -> None:
    assert normalise_code("\n\n  a\n\n\nb\n\n") == "  a\n\n\nb"


def test_blank_input_becomes_empty() -> None:
    assert normalise_code(" \n\t\n") == ""


@pytest.mark.parametrize("source", ["a  \r\n\r\n b\n\n", "x", "", "\n\n y \n"])
def test_normalisation_is_idempotent(source: str) -> None:
    once = normalise_code(source)
    assert normalise_code(once) == once


def test_hash_is_a_sha256_hex_digest() -> None:
    expected = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    assert hash_code("abc") == expected


@pytest.mark.parametrize("folder", ["0001-two-sum", "0009-palindrome-number"])
def test_real_leethub_solutions_normalise_cleanly(
    read_solution: Callable[[str], str], folder: str
) -> None:
    lines = normalise_code(read_solution(folder)).split("\n")
    assert lines[0] == "public class Solution {"
    assert lines[-1] == "}"
    assert all(line == line.rstrip() for line in lines)


def test_comments_are_preserved_verbatim(read_solution: Callable[[str], str]) -> None:
    assert "// FIXED: Changed i++ to j++" in normalise_code(read_solution("0001-two-sum"))
