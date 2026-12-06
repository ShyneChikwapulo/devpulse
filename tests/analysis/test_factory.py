import pytest

from devpulse.analysis.factory import build_provider


def test_none_means_no_provider() -> None:
    assert build_provider("none") is None


def test_an_unknown_provider_is_an_error_that_names_it_and_the_choices() -> None:
    with pytest.raises(ValueError, match="'gemini'.*available: none"):
        build_provider("gemini")
