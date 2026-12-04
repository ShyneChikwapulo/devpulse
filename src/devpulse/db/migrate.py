from pathlib import Path

from alembic import command
from alembic.config import Config
from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url

MIGRATIONS = Path(__file__).parent / "migrations"
URL_VARIABLE = "DEVPULSE_DATABASE_URL"


class DatabaseSettings(BaseSettings):
    """Only the database setting, so migrating does not need the webhook secret."""

    model_config = SettingsConfigDict(
        env_prefix="DEVPULSE_", env_file=".env", extra="ignore", frozen=True
    )

    database_url: SecretStr = Field(default=SecretStr(""), validate_default=True)

    @field_validator("database_url")
    @classmethod
    def require_a_url(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value():
            raise ValueError(f"set {URL_VARIABLE} to the database to migrate")
        return value


def alembic_config(url: str) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return config


def upgrade(url: str, revision: str = "head") -> None:
    command.upgrade(alembic_config(url), revision)


def downgrade(url: str, revision: str) -> None:
    command.downgrade(alembic_config(url), revision)


def main() -> int:
    url = DatabaseSettings().database_url.get_secret_value()
    print(f"migrating {make_url(url).render_as_string(hide_password=True)}")
    upgrade(url)
    print("done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
