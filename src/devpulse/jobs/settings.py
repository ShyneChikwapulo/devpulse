from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from devpulse.analysis.cloudflare import CLOUDFLARE_MODEL
from devpulse.analysis.gemini import DEFAULT_MODEL

URL_VARIABLE = "DEVPULSE_DATABASE_URL"


class WorkerSettings(BaseSettings):
    """Worker configuration, read from DEVPULSE_ variables and a local .env file."""

    model_config = SettingsConfigDict(
        env_prefix="DEVPULSE_", env_file=".env", extra="ignore", frozen=True
    )

    database_url: SecretStr = Field(default=SecretStr(""), validate_default=True)
    github_token: SecretStr | None = None
    github_repository: str | None = Field(default=None, pattern=r"^[\w.-]+/[\w.-]+$")
    owner_id: str = Field(default="local", min_length=1)
    analysis_provider: str = Field(default="none", min_length=1)
    analysis_second_opinion: bool = True
    gemini_api_key: SecretStr | None = None
    gemini_model: str = Field(default=DEFAULT_MODEL, min_length=1)
    fallback_provider: str = Field(default="none", min_length=1)
    cloudflare_account_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    cloudflare_api_token: SecretStr | None = None
    cloudflare_model: str = Field(default=CLOUDFLARE_MODEL, min_length=1)
    poll_settle_seconds: int = Field(default=120, ge=0, le=3600)
    poll_max_commits: int = Field(default=50, ge=1, le=250)

    @field_validator("database_url")
    @classmethod
    def require_a_url(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value():
            raise ValueError(f"set {URL_VARIABLE} to the database the worker should use")
        return value

    @field_validator(
        "github_token",
        "gemini_api_key",
        "cloudflare_account_id",
        "cloudflare_api_token",
        mode="before",
    )
    @classmethod
    def blank_means_not_set(cls, value: object) -> object:
        return None if value == "" else value

    @field_validator("analysis_provider", "fallback_provider", mode="before")
    @classmethod
    def provider_names_are_lowercase(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value
