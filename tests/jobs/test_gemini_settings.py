import pytest

from devpulse.analysis.gemini import DEFAULT_MODEL
from devpulse.jobs.run import main
from devpulse.jobs.settings import WorkerSettings

URL = "postgresql+psycopg://devpulse@db-host/devpulse"


def test_gemini_settings_default_to_no_key_and_the_default_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DEVPULSE_DATABASE_URL", URL)
    settings = WorkerSettings()
    assert settings.gemini_api_key is None
    assert settings.gemini_model == DEFAULT_MODEL


def test_the_key_is_read_and_never_shown(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVPULSE_DATABASE_URL", URL)
    monkeypatch.setenv("DEVPULSE_GEMINI_API_KEY", "secret-key-value")
    monkeypatch.setenv("DEVPULSE_GEMINI_MODEL", "gemini-x")
    settings = WorkerSettings()
    assert settings.gemini_api_key is not None
    assert settings.gemini_api_key.get_secret_value() == "secret-key-value"
    assert "secret-key-value" not in repr(settings)
    assert settings.gemini_model == "gemini-x"


def test_a_blank_key_means_no_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVPULSE_DATABASE_URL", URL)
    monkeypatch.setenv("DEVPULSE_GEMINI_API_KEY", "")
    assert WorkerSettings().gemini_api_key is None


def test_choosing_gemini_without_a_key_is_a_configuration_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DEVPULSE_DATABASE_URL", URL)
    monkeypatch.setenv("DEVPULSE_ANALYSIS_PROVIDER", "gemini")
    assert main(["--once"]) == 2
    assert "DEVPULSE_GEMINI_API_KEY" in capsys.readouterr().err
