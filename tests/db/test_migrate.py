from pathlib import Path

import pytest
from alembic.script import ScriptDirectory
from pydantic import ValidationError

from devpulse.db.migrate import DatabaseSettings, alembic_config

URL = "postgresql+psycopg://devpulse@127.0.0.1:5433/devpulse?application_name=a%20b"


def test_a_percent_sign_in_the_url_survives_the_config_file_syntax() -> None:
    assert alembic_config(URL).get_main_option("sqlalchemy.url") == URL


def test_the_migrations_ship_with_the_package() -> None:
    location = alembic_config(URL).get_main_option("script_location")
    assert location is not None
    assert (Path(location) / "env.py").is_file()
    assert any((Path(location) / "versions").glob("v0001_*.py"))


def test_the_history_has_a_single_head() -> None:
    script = ScriptDirectory.from_config(alembic_config(URL))
    assert script.get_heads() == ["0004"]


def test_migrating_needs_a_database_url(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DEVPULSE_DATABASE_URL", raising=False)
    with pytest.raises(ValidationError, match="DEVPULSE_DATABASE_URL"):
        DatabaseSettings()


def test_the_database_url_is_read_from_the_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DEVPULSE_DATABASE_URL", URL)
    assert DatabaseSettings().database_url.get_secret_value() == URL
