import pytest

from devpulse.analysis.cloudflare import CloudflareProvider
from devpulse.analysis.factory import build_analysis_provider, build_provider
from devpulse.analysis.fallback import FallbackProvider
from devpulse.analysis.gemini import GeminiProvider

ACCOUNT = "0123456789abcdef0123456789abcdef"


def test_cloudflare_is_built_from_its_account_and_token() -> None:
    provider = build_provider(
        "cloudflare", cloudflare_account_id=ACCOUNT, cloudflare_api_token="t", cloudflare_model="m"
    )
    assert isinstance(provider, CloudflareProvider)


def test_cloudflare_without_credentials_is_a_configuration_error() -> None:
    with pytest.raises(ValueError, match="DEVPULSE_CLOUDFLARE"):
        build_provider("cloudflare", cloudflare_account_id=ACCOUNT)


def test_a_named_fallback_wraps_the_primary() -> None:
    provider = build_analysis_provider(
        "gemini",
        "cloudflare",
        gemini_api_key="k",
        cloudflare_account_id=ACCOUNT,
        cloudflare_api_token="t",
    )
    assert isinstance(provider, FallbackProvider)
    assert provider.name == "gemini+cloudflare"


def test_no_fallback_returns_the_plain_primary() -> None:
    provider = build_analysis_provider("gemini", "none", gemini_api_key="k")
    assert isinstance(provider, GeminiProvider)


def test_with_analysis_off_a_fallback_changes_nothing() -> None:
    assert build_analysis_provider("none", "cloudflare") is None


def test_a_fallback_that_is_the_primary_is_refused() -> None:
    with pytest.raises(ValueError, match="must differ"):
        build_analysis_provider("gemini", "gemini", gemini_api_key="k")


def test_a_fallback_without_credentials_is_a_configuration_error() -> None:
    with pytest.raises(ValueError, match="DEVPULSE_CLOUDFLARE"):
        build_analysis_provider("gemini", "cloudflare", gemini_api_key="k")
