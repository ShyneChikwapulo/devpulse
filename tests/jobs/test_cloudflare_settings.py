from pathlib import Path

import pytest
from pydantic import ValidationError

from devpulse.analysis.cloudflare import CLOUDFLARE_MODEL
from devpulse.jobs.settings import WorkerSettings

ACCOUNT = "0123456789abcdef0123456789abcdef"


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DEVPULSE_DATABASE_URL", "postgresql+psycopg://x@localhost/db")
    for name in (
        "DEVPULSE_FALLBACK_PROVIDER",
        "DEVPULSE_CLOUDFLARE_ACCOUNT_ID",
        "DEVPULSE_CLOUDFLARE_API_TOKEN",
        "DEVPULSE_CLOUDFLARE_MODEL",
    ):
        monkeypatch.delenv(name, raising=False)


def test_the_fallback_is_off_by_default() -> None:
    settings = WorkerSettings()
    assert settings.fallback_provider == "none"
    assert settings.cloudflare_account_id is None
    assert settings.cloudflare_api_token is None
    assert settings.cloudflare_model == CLOUDFLARE_MODEL


def test_the_cloudflare_settings_are_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVPULSE_FALLBACK_PROVIDER", "  Cloudflare ")
    monkeypatch.setenv("DEVPULSE_CLOUDFLARE_ACCOUNT_ID", ACCOUNT)
    monkeypatch.setenv("DEVPULSE_CLOUDFLARE_API_TOKEN", "secret-token-value")
    monkeypatch.setenv("DEVPULSE_CLOUDFLARE_MODEL", "@cf/some/model")
    settings = WorkerSettings()
    assert settings.fallback_provider == "cloudflare"
    assert settings.cloudflare_account_id == ACCOUNT
    assert settings.cloudflare_api_token is not None
    assert settings.cloudflare_api_token.get_secret_value() == "secret-token-value"
    assert "secret-token-value" not in repr(settings)
    assert settings.cloudflare_model == "@cf/some/model"


def test_blank_values_mean_not_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVPULSE_CLOUDFLARE_ACCOUNT_ID", "")
    monkeypatch.setenv("DEVPULSE_CLOUDFLARE_API_TOKEN", "")
    settings = WorkerSettings()
    assert settings.cloudflare_account_id is None
    assert settings.cloudflare_api_token is None


def test_an_account_id_that_is_not_32_hex_characters_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEVPULSE_CLOUDFLARE_ACCOUNT_ID", "../accounts")
    with pytest.raises(ValidationError):
        WorkerSettings()
