from types import SimpleNamespace
from typing import cast

import pytest

from devpulse.analysis.fallback import FallbackProvider
from devpulse.analysis.providers import ProviderRateLimited, ProviderRequest
from devpulse.analysis.service import analyse_solution
from devpulse.core.events import SolutionEvent
from tests.analysis.fakes import ScriptedProvider
from tests.analysis.golden import analysis, as_json, two_sum_code

REQUEST = ProviderRequest(system="s", user="u", schema={})


@pytest.fixture(autouse=True)
def fixed_requests(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("devpulse.analysis.service.build_analysis_request", lambda event: REQUEST)
    monkeypatch.setattr("devpulse.analysis.service.build_opinion_request", lambda event: REQUEST)


def event() -> SolutionEvent:
    stand_in = SimpleNamespace(submission=SimpleNamespace(code=two_sum_code()))
    return cast(SolutionEvent, stand_in)


def test_an_answer_from_the_fallback_is_held_for_review() -> None:
    primary = ScriptedProvider([ProviderRateLimited("busy")], model="gemini-x")
    secondary = ScriptedProvider([as_json(analysis())], model="llama-x")
    outcome = analyse_solution(event(), FallbackProvider(primary, secondary), second_opinion=False)
    assert outcome.verdict.name == "NEEDS_REVIEW"
    assert any("fallback provider" in reason for reason in outcome.reasons)
    assert outcome.model == "llama-x"
    assert outcome.provider == "scripted+scripted"


def test_an_answer_from_the_primary_is_not_held_for_that_reason() -> None:
    primary = ScriptedProvider([as_json(analysis())], model="gemini-x")
    secondary = ScriptedProvider([], model="llama-x")
    outcome = analyse_solution(event(), FallbackProvider(primary, secondary), second_opinion=False)
    assert outcome.verdict.name == "READY"
    assert outcome.reasons == ()
