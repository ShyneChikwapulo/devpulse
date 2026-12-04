from pathlib import Path

import pytest
from pydantic import ValidationError

from devpulse.service.settings import Settings
from tests.service.support import SECRET


def test_a_missing_secret_stops_the_service() -> None:
    with pytest.raises(ValidationError, match="DEVPULSE_GITHUB_WEBHOOK_SECRET"):
        Settings()


def test_a_short_secret_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVPULSE_GITHUB_WEBHOOK_SECRET", "too-short")
    with pytest.raises(ValidationError, match="at least"):
        Settings()


def test_settings_are_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVPULSE_GITHUB_WEBHOOK_SECRET", SECRET)
    monkeypatch.setenv("DEVPULSE_GITHUB_REPOSITORY", "owner/name")
    monkeypatch.setenv("DEVPULSE_MAX_BODY_BYTES", "1234")
    settings = Settings()
    assert settings.github_webhook_secret.get_secret_value() == SECRET
    assert settings.github_repository == "owner/name"
    assert settings.max_body_bytes == 1234


def test_defaults_apply_when_only_the_secret_is_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVPULSE_GITHUB_WEBHOOK_SECRET", SECRET)
    settings = Settings()
    assert settings.github_repository is None
    assert settings.max_body_bytes == 10_000_000


def test_the_secret_is_hidden_when_settings_are_printed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEVPULSE_GITHUB_WEBHOOK_SECRET", SECRET)
    settings = Settings()
    assert SECRET not in repr(settings)
    assert SECRET not in str(settings)


@pytest.mark.parametrize("repository", ["owner", "a/b/c", "a b/c", ""])
def test_the_repository_must_be_owner_slash_name(
    monkeypatch: pytest.MonkeyPatch, repository: str
) -> None:
    monkeypatch.setenv("DEVPULSE_GITHUB_WEBHOOK_SECRET", SECRET)
    monkeypatch.setenv("DEVPULSE_GITHUB_REPOSITORY", repository)
    with pytest.raises(ValidationError):
        Settings()


def test_a_local_env_file_is_read_and_unrelated_entries_are_ignored(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text(
        f"DEVPULSE_GITHUB_WEBHOOK_SECRET={SECRET}\nSOMETHING_ELSE=1\n", encoding="utf-8"
    )
    assert Settings().github_webhook_secret.get_secret_value() == SECRET


def test_the_database_url_is_optional_and_hidden(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVPULSE_GITHUB_WEBHOOK_SECRET", SECRET)
    assert Settings().database_url is None
    monkeypatch.setenv("DEVPULSE_DATABASE_URL", "postgresql+psycopg://devpulse@db-host/devpulse")
    settings = Settings()
    assert settings.database_url is not None
    assert "db-host" not in repr(settings)
    assert settings.owner_id == "local"
