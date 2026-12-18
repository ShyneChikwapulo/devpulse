from typing import Any

import pytest

from devpulse.analysis.schema import AnalysisResult, ComplexityClaim
from devpulse.analysis.validation import compare_complexity, review_analysis
from devpulse.core.code import normalise_code
from tests.analysis.golden import (
    analysis,
    claim,
    live_palindrome_analysis,
    palindrome_code,
    two_sum_code,
)

CODE = normalise_code(two_sum_code())


def review(code: str = CODE, **overrides: Any) -> tuple[AnalysisResult, tuple[str, ...]]:
    result = review_analysis(AnalysisResult.model_validate(analysis(**overrides)), code)
    return result.result, result.reasons


def test_a_correct_analysis_of_the_real_solution_passes_cleanly() -> None:
    cleaned, reasons = review()
    assert reasons == ()
    assert cleaned.techniques == ["brute-force", "array"]


def test_a_claim_without_evidence_is_flagged() -> None:
    _, reasons = review(time_complexity=claim("O(n^2)", []))
    assert any("time complexity cites no lines" in reason for reason in reasons)


def test_a_cited_line_beyond_the_code_is_flagged() -> None:
    _, reasons = review(space_complexity=claim("O(1)", [3, 99]))
    assert any("line(s) 99" in reason and "16 lines" in reason for reason in reasons)


def test_a_claim_that_cites_only_blank_lines_is_flagged() -> None:
    result = AnalysisResult.model_validate(analysis(time_complexity=claim("O(n)", [2])))
    reasons = review_analysis(result, "int a;\n\nint b;").reasons
    assert any("only blank lines" in reason for reason in reasons)


def test_an_unreadable_big_o_and_an_empty_explanation_are_flagged() -> None:
    _, reasons = review(time_complexity=claim("quick", [4], ""))
    assert any("'quick' is not a readable Big-O" in reason for reason in reasons)
    assert any("time complexity has no explanation" in reason for reason in reasons)


def test_techniques_are_normalised_deduplicated_and_unknown_ones_dropped() -> None:
    cleaned, reasons = review(techniques=["Hash Map", "hash_map", "magic", "Two-Pointers"])
    assert cleaned.techniques == ["hash-map", "two-pointers"]
    assert reasons == ()


def test_no_recognised_technique_is_flagged() -> None:
    _, reasons = review(techniques=["magic", "wizardry"])
    assert any("no" in reason and "technique" in reason for reason in reasons)


def test_at_most_five_techniques_are_kept() -> None:
    cleaned, _ = review(techniques=["array", "string", "math", "stack", "queue", "tree", "graph"])
    assert len(cleaned.techniques) == 5


def test_a_short_approach_is_flagged() -> None:
    _, reasons = review(approach="Loops.")
    assert any("too short" in reason for reason in reasons)


@pytest.mark.parametrize(
    "caption",
    [
        "Two Sum checks every pair. Would a hash map be faster here?",
        "Two nested loops over i and j check every pair. Would a hash map be faster here?",
    ],
)
def test_a_caption_that_is_not_in_first_person_is_flagged(caption: str) -> None:
    _, reasons = review(caption=caption)
    assert any("not in first person" in reason for reason in reasons)


@pytest.mark.parametrize(
    "caption",
    [
        "I solved Two Sum by brute force. Would a hash map be faster here?",
        "My solution checks every pair of values. What would you change?",
    ],
)
def test_a_first_person_caption_with_a_hook_and_a_question_passes(caption: str) -> None:
    _, reasons = review(caption=caption)
    assert reasons == ()


def test_a_caption_without_a_question_is_flagged() -> None:
    _, reasons = review(caption="I solved Two Sum by checking every pair of values.")
    assert any("does not end with a question" in reason for reason in reasons)


def test_a_hook_over_120_characters_is_flagged() -> None:
    hook = "I solved Two Sum by checking " + "every single pair of values " * 5 + "one by one."
    _, reasons = review(caption=f"{hook} Would a hash map be faster here?")
    assert any("first sentence" in reason and "over 120" in reason for reason in reasons)


@pytest.mark.parametrize(
    "phrase",
    ["I struggled with this one.", "It took me hours.", "I finally got it.", "I learned a lot."],
)
def test_a_caption_that_claims_experience_is_flagged(phrase: str) -> None:
    _, reasons = review(caption=f"I solved Two Sum. {phrase} Would a hash map be faster here?")
    assert any("claims experience" in reason for reason in reasons)


def test_an_empty_or_overlong_caption_is_flagged() -> None:
    assert any("empty" in reason for reason in review(caption="  ")[1])
    assert any("281 characters" in reason for reason in review(caption="x" * 281)[1])


def test_low_confidence_is_flagged_but_medium_is_not() -> None:
    assert any("low confidence" in reason for reason in review(confidence="low")[1])
    assert review(confidence="medium")[1] == ()


def test_each_concern_becomes_a_reason() -> None:
    _, reasons = review(concerns=["the code looks incomplete", " ", "unclear input"])
    assert reasons == (
        "the model raised a concern: the code looks incomplete",
        "the model raised a concern: unclear input",
    )


def make_claim(big_o: str) -> ComplexityClaim:
    return ComplexityClaim.model_validate(claim(big_o, [1]))


@pytest.mark.parametrize(
    ("first", "second"),
    [("O(n^2)", "O(n\u00b2)"), ("O(m + n)", "O(n + m)"), ("O(log n)", "O(log(n))")],
)
def test_the_same_complexity_written_differently_does_not_disagree(first: str, second: str) -> None:
    assert compare_complexity("time", make_claim(first), make_claim(second)) is None


def test_different_complexities_disagree() -> None:
    reason = compare_complexity("time", make_claim("O(n)"), make_claim("O(n^2)"))
    assert reason == "the two opinions disagree on time complexity: 'O(n)' against 'O(n^2)'"


def test_an_unreadable_second_opinion_is_reported_but_an_unreadable_first_is_not() -> None:
    assert "not readable" in str(compare_complexity("space", make_claim("O(1)"), make_claim("x")))
    assert compare_complexity("space", make_claim("x"), make_claim("O(1)")) is None


def test_the_real_corrupted_answer_from_gemini_is_caught() -> None:
    result = AnalysisResult.model_validate(live_palindrome_analysis())
    reviewed = review_analysis(result, normalise_code(palindrome_code()))
    assert len([reason for reason in reviewed.reasons if "caption" not in reason]) == 2
    assert any("stray whitespace" in reason for reason in reviewed.reasons)
    assert any("dynamic-programming" in reason for reason in reviewed.reasons)
    assert reviewed.result.approach.startswith("dynamic-programming checks")


def test_leading_whitespace_in_the_approach_is_flagged_and_removed() -> None:
    cleaned, reasons = review(
        approach="  Scans every pair of values and returns the first match that is found."
    )
    assert any("stray whitespace" in reason for reason in reasons)
    assert cleaned.approach.startswith("Scans")


def test_a_hyphenated_technique_in_the_prose_that_is_not_listed_is_flagged() -> None:
    _, reasons = review(approach="A sliding-window scan over every pair of values in the array.")
    assert any("sliding-window" in reason for reason in reasons)


def test_a_hyphenated_technique_that_is_listed_may_appear_in_the_prose() -> None:
    _, reasons = review(approach="A brute-force scan over every pair of values in the array.")
    assert reasons == ()


def test_the_real_complexity_answers_for_palindrome_no_longer_disagree() -> None:
    live = live_palindrome_analysis()
    first = make_claim(live["time_complexity"]["big_o"])
    assert compare_complexity("time", first, make_claim("O(log x)")) is None


@pytest.mark.parametrize("start", [":", ",", "-", "."])
def test_an_approach_that_starts_with_punctuation_is_flagged(start: str) -> None:
    _, reasons = review(
        approach=f"{start} Generally, it scans every pair of values and returns the first match."
    )
    assert any("starts with punctuation" in reason for reason in reasons)


def test_an_approach_made_of_capitalised_words_is_flagged() -> None:
    _, reasons = review(
        approach="Generally Checks Every Pair Of Values And Returns The First Match Found Here"
    )
    assert any("mostly capitalised" in reason for reason in reasons)


def test_a_few_proper_nouns_in_an_approach_are_not_flagged() -> None:
    _, reasons = review(
        approach=(
            "It uses a Dictionary to map each value to its index, then looks up the Target "
            "minus the current value."
        )
    )
    assert reasons == ()


def test_the_approach_name_may_be_in_title_case() -> None:
    _, reasons = review(approach_name="Reversing The Integer With Modulo")
    assert reasons == ()
