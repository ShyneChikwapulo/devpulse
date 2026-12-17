import pytest

from devpulse.analysis.fallback import FallbackProvider
from devpulse.analysis.providers import (
    ProviderRateLimited,
    ProviderRejected,
    ProviderRequest,
    ProviderUnavailable,
)
from tests.analysis.fakes import ScriptedProvider

REQUEST = ProviderRequest(system="s", user="u", schema={})


def test_the_primary_answers_when_it_can() -> None:
    primary = ScriptedProvider(["first"], model="gemini-x")
    secondary = ScriptedProvider([], model="llama-x")
    reply = FallbackProvider(primary, secondary).generate(REQUEST)
    assert reply.text == "first"
    assert reply.model == "gemini-x"
    assert reply.fallback is False
    assert secondary.requests == []


@pytest.mark.parametrize("error", [ProviderRateLimited("busy"), ProviderUnavailable("down")])
def test_a_busy_primary_hands_the_request_to_the_secondary_and_marks_the_reply(
    error: Exception,
) -> None:
    primary = ScriptedProvider([error], model="gemini-x")
    secondary = ScriptedProvider(["second"], model="llama-x")
    reply = FallbackProvider(primary, secondary).generate(REQUEST)
    assert reply.text == "second"
    assert reply.model == "llama-x"
    assert reply.fallback is True
    assert secondary.requests == [REQUEST]


def test_a_rejection_does_not_fall_back() -> None:
    primary = ScriptedProvider([ProviderRejected("bad key")])
    secondary = ScriptedProvider([])
    with pytest.raises(ProviderRejected):
        FallbackProvider(primary, secondary).generate(REQUEST)
    assert secondary.requests == []


def test_a_secondary_that_rejects_leaves_the_error_of_the_primary() -> None:
    primary = ScriptedProvider([ProviderUnavailable("down")])
    secondary = ScriptedProvider([ProviderRejected("bad token")])
    with pytest.raises(ProviderUnavailable, match="down"):
        FallbackProvider(primary, secondary).generate(REQUEST)


def test_when_both_are_busy_the_shorter_wait_is_raised() -> None:
    daily_quota = ProviderRateLimited("quota", 21 * 3600.0)
    primary = ScriptedProvider([daily_quota])
    secondary = ScriptedProvider([ProviderUnavailable("blip")])
    with pytest.raises(ProviderUnavailable, match="blip"):
        FallbackProvider(primary, secondary).generate(REQUEST)


def test_when_both_are_busy_the_primary_wins_a_tie_or_a_shorter_wait() -> None:
    primary = ScriptedProvider([ProviderUnavailable("blip")])
    secondary = ScriptedProvider([ProviderRateLimited("quota", 3600.0)])
    with pytest.raises(ProviderUnavailable, match="blip"):
        FallbackProvider(primary, secondary).generate(REQUEST)


def test_the_name_holds_both_providers() -> None:
    provider = FallbackProvider(ScriptedProvider([]), ScriptedProvider([]))
    assert provider.name == "scripted+scripted"
