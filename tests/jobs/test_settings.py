import pytest
from pydantic import ValidationError

from devpulse.jobs.run import main
from devpulse.jobs.settings import WorkerSettings

URL = "postgresql+psycopg://devpulse@db-host/devpulse"


def test_a_database_url_is_required() -> None:
    with pytest.raises(ValidationError, match="DEVPULSE_DATABASE_URL"):
        WorkerSettings()


def test_the_github_settings_are_optional_and_the_token_is_hidden(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEVPULSE_DATABASE_URL", URL)
    settings = WorkerSettings()
    assert settings.github_token is None
    assert settings.github_repository is None
    monkeypatch.setenv("DEVPULSE_GITHUB_TOKEN", "not-a-real-token")
    monkeypatch.setenv("DEVPULSE_GITHUB_REPOSITORY", "owner/name")
    settings = WorkerSettings()
    assert settings.github_token is not None
    assert settings.github_token.get_secret_value() == "not-a-real-token"
    assert settings.github_repository == "owner/name"
    assert "not-a-real-token" not in repr(settings)
    assert "db-host" not in repr(settings)


def test_a_blank_token_means_no_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVPULSE_DATABASE_URL", URL)
    monkeypatch.setenv("DEVPULSE_GITHUB_TOKEN", "")
    assert WorkerSettings().github_token is None


@pytest.mark.parametrize("repository", ["owner", "a/b/c", "a b/c"])
def test_the_repository_must_be_owner_slash_name(
    monkeypatch: pytest.MonkeyPatch, repository: str
) -> None:
    monkeypatch.setenv("DEVPULSE_DATABASE_URL", URL)
    monkeypatch.setenv("DEVPULSE_GITHUB_REPOSITORY", repository)
    with pytest.raises(ValidationError):
        WorkerSettings()


def test_the_command_reports_missing_configuration(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["--once"]) == 2
    assert "DEVPULSE_DATABASE_URL" in capsys.readouterr().err
