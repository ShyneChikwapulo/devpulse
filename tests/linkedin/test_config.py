from pathlib import Path

import pytest

from devpulse.linkedin.client import LinkedInClient
from devpulse.linkedin.config import LinkedInConfigError, build_linkedin
from devpulse.publish.settings import PublishSettings

NAMES = ["ACCESS_TOKEN", "MEMBER_ID", "FROM"]


@pytest.fixture(autouse=True)
def clean(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    for name in NAMES:
        monkeypatch.delenv(f"DEVPULSE_LINKEDIN_{name}", raising=False)


def test_nothing_set_means_linkedin_is_not_used() -> None:
    assert build_linkedin(PublishSettings()) is None


def test_a_token_without_a_member_id_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVPULSE_LINKEDIN_ACCESS_TOKEN", "token-value")
    with pytest.raises(LinkedInConfigError, match="DEVPULSE_LINKEDIN_MEMBER_ID"):
        build_linkedin(PublishSettings())


def test_a_member_id_without_a_token_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVPULSE_LINKEDIN_MEMBER_ID", "member-1")
    with pytest.raises(LinkedInConfigError, match="DEVPULSE_LINKEDIN_ACCESS_TOKEN"):
        build_linkedin(PublishSettings())


def test_a_token_without_a_start_date_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVPULSE_LINKEDIN_ACCESS_TOKEN", "token-value")
    monkeypatch.setenv("DEVPULSE_LINKEDIN_MEMBER_ID", "member-1")
    with pytest.raises(LinkedInConfigError, match="DEVPULSE_LINKEDIN_FROM"):
        build_linkedin(PublishSettings())


def test_a_complete_configuration_gives_a_client(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVPULSE_LINKEDIN_ACCESS_TOKEN", "token-value")
    monkeypatch.setenv("DEVPULSE_LINKEDIN_MEMBER_ID", "member-1")
    monkeypatch.setenv("DEVPULSE_LINKEDIN_FROM", "2026-12-16")
    assert isinstance(build_linkedin(PublishSettings()), LinkedInClient)
