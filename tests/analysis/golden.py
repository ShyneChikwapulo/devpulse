import json
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).parents[1] / "fixtures" / "leethub"


def two_sum_code() -> str:
    return (FIXTURES / "0001-two-sum" / "0001-two-sum.cs").read_text(encoding="utf-8")


def palindrome_code() -> str:
    path = FIXTURES / "0009-palindrome-number" / "0009-palindrome-number.cs"
    return path.read_text(encoding="utf-8")


def claim(
    big_o: str, lines: list[int], explanation: str = "The loops decide it."
) -> dict[str, Any]:
    return {"big_o": big_o, "explanation": explanation, "evidence_lines": lines}


def analysis(**overrides: Any) -> dict[str, Any]:
    """A correct analysis of the real Two Sum solution, which is brute force."""
    data: dict[str, Any] = {
        "approach_name": "Brute force with nested loops",
        "approach": (
            "For each index i it scans every later index j and returns the first pair whose "
            "sum equals the target, or an empty array when there is none."
        ),
        "time_complexity": claim("O(n^2)", [4, 7], "Two nested loops over the array."),
        "space_complexity": claim("O(1)", [10, 14], "Only the loop indices and the result array."),
        "techniques": ["brute-force", "array"],
        "caption": (
            "I solved Two Sum by checking every pair of numbers. It runs in quadratic time with "
            "constant extra space. Would you reach for a hash map instead?"
        ),
        "confidence": "high",
        "concerns": [],
    }
    data.update(overrides)
    return data


def opinion(time: str = "O(n^2)", space: str = "O(1)") -> dict[str, Any]:
    return {
        "time_complexity": claim(time, [4, 7]),
        "space_complexity": claim(space, [10, 14]),
    }


def as_json(data: dict[str, Any]) -> str:
    return json.dumps(data)


def live_palindrome_analysis() -> dict[str, Any]:
    """What gemini-3.6-flash really returned for Palindrome Number on 2026-12-08.

    The approach starts with a stray technique name, which the rules did not catch at the time.
    """
    return {
        "approach_name": "Reversing the Integer",
        "approach": (
            " dynamic-programming checks if the input integer is negative, returning false "
            "immediately if it is. It then copies the input and iteratively extracts its decimal "
            "digits using modulo 10 arithmetic to construct the reversed integer. Finally, it "
            "checks if the reversed number equals the original integer."
        ),
        "time_complexity": claim(
            "O(log10 x)",
            [10, 12, 13, 14],
            "The while loop runs once per decimal digit of the input x, "
            "resulting in iterations proportional to log10(x).",
        ),
        "space_complexity": claim(
            "O(1)",
            [7, 8, 12],
            "Only a few primitive scalar variables are allocated to store the reversed number "
            "and intermediate digits, taking constant extra space.",
        ),
        "techniques": ["math", "iteration"],
        "caption": (
            "This C# solution checks if an integer is a palindrome by reconstructing its digits "
            "in reverse order arithmetically and comparing the result to the original value."
        ),
        "confidence": "high",
        "concerns": [],
    }
