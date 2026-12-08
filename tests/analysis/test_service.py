import pytest

from devpulse.analysis.prompt import PROMPT_VERSION
from devpulse.analysis.providers import ProviderRateLimited
from devpulse.analysis.service import Verdict, analyse_solution
from tests.analysis.fakes import ScriptedProvider
from tests.analysis.golden import analysis, as_json, claim, opinion, two_sum_code
from tests.db.events import make_event

EVENT = make_event(code=two_sum_code())


def test_a_correct_analysis_with_a_matching_second_opinion_is_ready() -> None:
    provider = ScriptedProvider([as_json(analysis()), as_json(opinion())])
    outcome = analyse_solution(EVENT, provider)
    assert outcome.verdict is Verdict.READY
    assert outcome.reasons == ()
    assert outcome.result is not None
    assert outcome.result.time_complexity.big_o == "O(n^2)"
    assert outcome.result.techniques == ["brute-force", "array"]
    assert (outcome.provider, outcome.model, outcome.prompt_version) == (
        "scripted",
        "scripted-1",
        PROMPT_VERSION,
    )
    assert (outcome.input_tokens, outcome.output_tokens) == (200, 100)
    assert len(provider.requests) == 2


def test_the_second_opinion_is_asked_without_the_first_answer() -> None:
    provider = ScriptedProvider([as_json(analysis()), as_json(opinion())])
    analyse_solution(EVENT, provider)
    assert "brute force" not in provider.requests[1].user.lower()
    assert provider.requests[1].schema != provider.requests[0].schema


def test_a_disagreeing_second_opinion_needs_review() -> None:
    provider = ScriptedProvider([as_json(analysis()), as_json(opinion(time="O(n)"))])
    outcome = analyse_solution(EVENT, provider)
    assert outcome.verdict is Verdict.NEEDS_REVIEW
    assert any("disagree on time complexity" in reason for reason in outcome.reasons)
    assert outcome.result is not None


def test_the_second_opinion_can_be_switched_off() -> None:
    provider = ScriptedProvider([as_json(analysis())])
    outcome = analyse_solution(EVENT, provider, second_opinion=False)
    assert outcome.verdict is Verdict.READY
    assert len(provider.requests) == 1


def test_an_answer_that_fails_a_rule_needs_review_even_when_the_opinion_agrees() -> None:
    bad = analysis(space_complexity=claim("O(1)", [99]))
    outcome = analyse_solution(EVENT, ScriptedProvider([as_json(bad), as_json(opinion())]))
    assert outcome.verdict is Verdict.NEEDS_REVIEW
    assert any("line(s) 99" in reason for reason in outcome.reasons)


def test_an_unreadable_answer_is_asked_for_again() -> None:
    replies = ["not json at all", as_json(analysis()), as_json(opinion())]
    provider = ScriptedProvider(replies)
    outcome = analyse_solution(EVENT, provider)
    assert outcome.verdict is Verdict.READY
    assert len(provider.requests) == 3
    assert (outcome.input_tokens, outcome.output_tokens) == (300, 150)


def test_an_answer_wrapped_in_a_code_fence_is_accepted() -> None:
    fenced = "```json\n" + as_json(analysis()) + "\n```"
    outcome = analyse_solution(EVENT, ScriptedProvider([fenced]), second_opinion=False)
    assert outcome.verdict is Verdict.READY


def test_two_unreadable_answers_need_review_without_a_second_opinion_call() -> None:
    provider = ScriptedProvider(["nope", "still nope"])
    outcome = analyse_solution(EVENT, provider)
    assert outcome.verdict is Verdict.NEEDS_REVIEW
    assert outcome.result is None
    assert outcome.reasons == ("the model's answer could not be read as the expected JSON",)
    assert len(provider.requests) == 2


def test_an_unreadable_second_opinion_needs_review() -> None:
    provider = ScriptedProvider([as_json(analysis()), "nope", "nope"])
    outcome = analyse_solution(EVENT, provider)
    assert outcome.verdict is Verdict.NEEDS_REVIEW
    assert "the second opinion on complexity could not be read" in outcome.reasons


def test_provider_errors_are_not_swallowed() -> None:
    provider = ScriptedProvider([ProviderRateLimited("slow down", 30.0)])
    with pytest.raises(ProviderRateLimited) as caught:
        analyse_solution(EVENT, provider)
    assert caught.value.retry_after_seconds == 30.0


def test_a_second_opinion_that_cannot_be_reached_keeps_the_first_answer_for_review() -> None:
    provider = ScriptedProvider([as_json(analysis()), ProviderRateLimited("daily limit", 3600.0)])
    outcome = analyse_solution(EVENT, provider)
    assert outcome.verdict is Verdict.NEEDS_REVIEW
    assert outcome.result is not None
    assert outcome.result.time_complexity.big_o == "O(n^2)"
    assert len(outcome.reasons) == 1
    assert "second opinion was unavailable (ProviderRateLimited)" in outcome.reasons[0]
    assert (outcome.input_tokens, outcome.output_tokens) == (100, 50)
    assert len(provider.requests) == 2
