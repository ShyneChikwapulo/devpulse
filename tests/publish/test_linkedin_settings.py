from datetime import date
from pathlib import Path

import pytest
from pydantic import ValidationError

from devpulse.publish.settings import PublishSettings

NAMES = [
    "CLIENT_ID",
    "CLIENT_SECRET",
    "ACCESS_TOKEN",
    "MEMBER_ID",
    "TOKEN_EXPIRES",
    "FROM",
    "LINK_URL",
    "VERSION",
]


@pytest.fixture(autouse=True)
def no_linkedin_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    for name in NAMES:
        monkeypatch.delenv(f"DEVPULSE_LINKEDIN_{name}", raising=False)


def read() -> PublishSettings:
    return PublishSettings()


def test_linkedin_is_off_by_default() -> None:
    settings = read()
    assert settings.linkedin_client_id is None
    assert settings.linkedin_client_secret is None
    assert settings.linkedin_access_token is None
    assert settings.linkedin_member_id is None
    assert settings.linkedin_token_expires is None
    assert settings.linkedin_version == "202611"


@pytest.mark.parametrize("name", NAMES[:-1])
def test_a_blank_value_means_not_set(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setenv(f"DEVPULSE_LINKEDIN_{name}", "")
    settings = read()
    assert getattr(settings, f"linkedin_{name.lower()}") is None


def test_values_are_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVPULSE_LINKEDIN_ACCESS_TOKEN", "token-value")
    monkeypatch.setenv("DEVPULSE_LINKEDIN_MEMBER_ID", "member-1")
    monkeypatch.setenv("DEVPULSE_LINKEDIN_TOKEN_EXPIRES", "2027-02-13")
    settings = read()
    assert settings.linkedin_access_token is not None
    assert settings.linkedin_access_token.get_secret_value() == "token-value"
    assert settings.linkedin_member_id == "member-1"
    assert settings.linkedin_token_expires == date(2027, 2, 13)


def test_the_secrets_are_not_shown_when_the_settings_are_printed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEVPULSE_LINKEDIN_ACCESS_TOKEN", "token-value")
    monkeypatch.setenv("DEVPULSE_LINKEDIN_CLIENT_SECRET", "secret-value")
    shown = repr(read())
    assert "token-value" not in shown
    assert "secret-value" not in shown


@pytest.mark.parametrize("version", ["2026-11", "26", "abcdef"])
def test_a_bad_version_is_rejected(monkeypatch: pytest.MonkeyPatch, version: str) -> None:
    monkeypatch.setenv("DEVPULSE_LINKEDIN_VERSION", version)
    with pytest.raises(ValidationError):
        read()


def test_a_bad_expiry_date_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVPULSE_LINKEDIN_TOKEN_EXPIRES", "soon")
    with pytest.raises(ValidationError):
        read()


def test_the_start_date_and_the_link_are_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVPULSE_LINKEDIN_FROM", "2026-12-16")
    monkeypatch.setenv("DEVPULSE_LINKEDIN_LINK_URL", "https://site.example.invalid/feed")
    settings = read()
    assert settings.linkedin_from == date(2026, 12, 16)
    assert settings.linkedin_link_url == "https://site.example.invalid/feed"
