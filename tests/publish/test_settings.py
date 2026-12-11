from datetime import datetime, time, timedelta

import pytest
from pydantic import ValidationError

from devpulse.publish.settings import PublishSettings


def test_everything_is_optional_and_the_defaults_are_safe() -> None:
    settings = PublishSettings()
    assert settings.database_url is None
    assert settings.portfolio_repository is None
    assert settings.portfolio_token is None
    assert (settings.owner_id, settings.portfolio_base_branch) == ("local", "main")
    assert (settings.timezone, settings.rasterizer) == ("UTC", "playwright")


def test_the_settings_are_read_and_secrets_stay_hidden(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVPULSE_DATABASE_URL", "postgresql+psycopg://u@db-host/d")
    monkeypatch.setenv("DEVPULSE_PORTFOLIO_REPOSITORY", "owner/name")
    monkeypatch.setenv("DEVPULSE_PORTFOLIO_TOKEN", "secret-token-value")
    monkeypatch.setenv("DEVPULSE_PORTFOLIO_BASE_BRANCH", "develop")
    monkeypatch.setenv("DEVPULSE_RASTERIZER", "chrome")
    settings = PublishSettings()
    assert settings.portfolio_repository == "owner/name"
    assert settings.portfolio_token is not None
    assert settings.portfolio_token.get_secret_value() == "secret-token-value"
    assert (settings.portfolio_base_branch, settings.rasterizer) == ("develop", "chrome")
    assert "secret-token-value" not in repr(settings)
    assert "db-host" not in repr(settings)


def test_blank_values_mean_not_set(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("DATABASE_URL", "PORTFOLIO_TOKEN", "PORTFOLIO_REPOSITORY"):
        monkeypatch.setenv(f"DEVPULSE_{name}", "")
    settings = PublishSettings()
    assert settings.database_url is None
    assert settings.portfolio_token is None
    assert settings.portfolio_repository is None


def test_the_timezone_gives_local_times(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVPULSE_TIMEZONE", "Africa/Johannesburg")
    zone = PublishSettings().zone()
    assert zone.utcoffset(datetime(2026, 12, 9)) == timedelta(hours=2)


@pytest.mark.parametrize("value", ["Nowhere/Land", "../etc/passwd", "not a zone"])
def test_an_unknown_timezone_is_refused(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("DEVPULSE_TIMEZONE", value)
    with pytest.raises(ValidationError, match="not a known timezone"):
        PublishSettings()


@pytest.mark.parametrize("value", ["owner", "a/b/c", "a b/c"])
def test_the_repository_must_look_like_owner_slash_name(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("DEVPULSE_PORTFOLIO_REPOSITORY", value)
    with pytest.raises(ValidationError):
        PublishSettings()


def test_the_daily_and_per_pull_request_limits_have_safe_defaults_and_bounds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = PublishSettings()
    assert (settings.publish_max_per_day, settings.publish_max_posts) == (1, 3)
    monkeypatch.setenv("DEVPULSE_PUBLISH_MAX_PER_DAY", "3")
    monkeypatch.setenv("DEVPULSE_PUBLISH_MAX_POSTS", "10")
    assert PublishSettings().publish_max_per_day == 3
    for name, bad in (
        ("PUBLISH_MAX_PER_DAY", "4"),
        ("PUBLISH_MAX_PER_DAY", "0"),
        ("PUBLISH_MAX_POSTS", "11"),
    ):
        monkeypatch.setenv(f"DEVPULSE_{name}", bad)
        with pytest.raises(ValidationError):
            PublishSettings()
        monkeypatch.setenv(f"DEVPULSE_{name}", "1")


def test_the_scheduling_settings_have_safe_defaults_and_are_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = PublishSettings()
    assert settings.auto_approve is False
    assert settings.publish_at == time(15, 30)
    assert (settings.tick_seconds, settings.analysis_retry_minutes) == (60, 30)
    monkeypatch.setenv("DEVPULSE_AUTO_APPROVE", "true")
    monkeypatch.setenv("DEVPULSE_PUBLISH_AT", "16:30")
    monkeypatch.setenv("DEVPULSE_TICK_SECONDS", "120")
    monkeypatch.setenv("DEVPULSE_ANALYSIS_RETRY_MINUTES", "0")
    settings = PublishSettings()
    assert settings.auto_approve is True
    assert settings.publish_at == time(16, 30)
    assert (settings.tick_seconds, settings.analysis_retry_minutes) == (120, 0)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("PUBLISH_AT", "25:00"),
        ("PUBLISH_AT", "soon"),
        ("TICK_SECONDS", "1"),
        ("ANALYSIS_RETRY_MINUTES", "-1"),
    ],
)
def test_bad_scheduling_settings_are_refused(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(f"DEVPULSE_{name}", value)
    with pytest.raises(ValidationError):
        PublishSettings()


def test_links_are_shown_unless_hiding_them_is_asked_for(monkeypatch: pytest.MonkeyPatch) -> None:
    assert PublishSettings().hide_links is False
    monkeypatch.setenv("DEVPULSE_HIDE_LINKS", "true")
    assert PublishSettings().hide_links is True
