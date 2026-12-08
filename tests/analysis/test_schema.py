import json

import pytest
from pydantic import ValidationError

from devpulse.analysis.schema import (
    TECHNIQUES,
    AnalysisResult,
    analysis_schema,
    inline_definitions,
    normalise_big_o,
    opinion_schema,
)
from tests.analysis.golden import analysis


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("O(n^2)", "o(N\u00b2)"),
        ("O(m + n)", "O(n+m)"),
        ("O(log n)", "O(log(n))"),
        ("O(n * m)", "O(n\u00d7m)"),
        ("O( 1 )", "O(1)"),
    ],
)
def test_equivalent_spellings_normalise_alike(first: str, second: str) -> None:
    assert normalise_big_o(first) == normalise_big_o(second)


def test_different_complexities_stay_different() -> None:
    assert normalise_big_o("O(n)") != normalise_big_o("O(n^2)")
    assert normalise_big_o("O(n log n)") != normalise_big_o("O(n)")


@pytest.mark.parametrize(
    "text", ["fast", "O()", "O(n", "n^2", "O(" + "n" * 50 + ")", "O(n!)", "O(n+)", "O(n;DROP)"]
)
def test_unreadable_claims_are_rejected(text: str) -> None:
    with pytest.raises(ValueError, match="O\\(|Big-O|empty"):
        normalise_big_o(text)


def test_references_are_replaced_by_their_definitions() -> None:
    schema = {
        "$defs": {"A": {"type": "object", "properties": {"x": {"type": "integer"}}}},
        "type": "object",
        "properties": {"a": {"$ref": "#/$defs/A", "description": "an A"}},
    }
    assert inline_definitions(schema) == {
        "type": "object",
        "properties": {
            "a": {
                "type": "object",
                "properties": {"x": {"type": "integer"}},
                "description": "an A",
            }
        },
    }


def test_the_analysis_schema_has_no_references_and_requires_every_field() -> None:
    schema = analysis_schema()
    text = json.dumps(schema)
    assert "$ref" not in text
    assert "$defs" not in text
    assert set(schema["required"]) == {
        "approach_name",
        "approach",
        "time_complexity",
        "space_complexity",
        "techniques",
        "caption",
        "confidence",
        "concerns",
    }
    assert schema["properties"]["confidence"]["enum"] == ["high", "medium", "low"]


def test_the_opinion_schema_asks_only_for_the_two_complexities() -> None:
    schema = opinion_schema()
    assert set(schema["properties"]) == {"time_complexity", "space_complexity"}
    assert "$ref" not in json.dumps(schema)


def test_a_complete_answer_parses_and_extra_fields_are_ignored() -> None:
    result = AnalysisResult.model_validate(analysis(surprise="ignored"))
    assert result.time_complexity.big_o == "O(n^2)"
    assert result.confidence == "high"


def test_a_missing_field_is_an_error() -> None:
    data = analysis()
    del data["caption"]
    with pytest.raises(ValidationError):
        AnalysisResult.model_validate(data)


def test_the_technique_list_is_clean() -> None:
    assert len(set(TECHNIQUES)) == len(TECHNIQUES)
    assert all(name == name.lower() and " " not in name for name in TECHNIQUES)


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("O(log10 n)", "O(log n)"),
        ("O(log2 n)", "O(lg n)"),
        ("O(ln n)", "O(log(n))"),
        ("O(n log2 n)", "O(n log n)"),
    ],
)
def test_the_base_of_a_logarithm_does_not_matter(first: str, second: str) -> None:
    assert normalise_big_o(first) == normalise_big_o(second)


def test_a_logarithm_still_differs_from_a_linear_cost() -> None:
    assert normalise_big_o("O(log10 n)") != normalise_big_o("O(n)")
