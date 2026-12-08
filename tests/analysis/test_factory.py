import pytest

from devpulse.analysis.factory import build_provider
from devpulse.analysis.gemini import GeminiProvider


def test_none_means_no_provider() -> None:
    assert build_provider("none") is None


@pytest.mark.parametrize("key", [None, ""])
def test_gemini_needs_a_key(key: str | None) -> None:
    with pytest.raises(ValueError, match="DEVPULSE_GEMINI_API_KEY"):
        build_provider("gemini", gemini_api_key=key)


def test_gemini_is_built_with_its_key_and_model() -> None:
    provider = build_provider("gemini", gemini_api_key="k", gemini_model="gemini-x")
    assert isinstance(provider, GeminiProvider)
    assert provider.name == "gemini"


def test_an_unknown_provider_is_an_error_that_names_it_and_the_choices() -> None:
    with pytest.raises(ValueError, match="'nope'.*available: none, gemini"):
        build_provider("nope")
