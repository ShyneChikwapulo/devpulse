from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

MIN_SECRET_LENGTH = 16
SECRET_VARIABLE = "DEVPULSE_GITHUB_WEBHOOK_SECRET"


class Settings(BaseSettings):
    """Service configuration, read from DEVPULSE_ variables and a local .env file."""

    model_config = SettingsConfigDict(
        env_prefix="DEVPULSE_", env_file=".env", extra="ignore", frozen=True
    )

    github_webhook_secret: SecretStr = Field(default=SecretStr(""), validate_default=True)
    github_repository: str | None = Field(default=None, pattern=r"^[\w.-]+/[\w.-]+$")
    max_body_bytes: int = Field(default=10_000_000, ge=1)
    database_url: SecretStr | None = None
    owner_id: str = Field(default="local", min_length=1)

    @field_validator("github_webhook_secret")
    @classmethod
    def require_a_long_secret(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value()) < MIN_SECRET_LENGTH:
            raise ValueError(
                f"set {SECRET_VARIABLE} to a random string "
                f"of at least {MIN_SECRET_LENGTH} characters"
            )
        return value
