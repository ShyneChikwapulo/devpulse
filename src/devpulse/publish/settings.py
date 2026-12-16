from datetime import date, time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

HARD_MAX_PER_DAY = 3
MAX_POSTS_PER_PUBLICATION = 10


class PublishSettings(BaseSettings):
    """Publishing configuration, read from DEVPULSE_ variables and a local .env file.

    Every setting is optional here, because each command needs a different few. The commands
    say which ones they are missing.
    """

    model_config = SettingsConfigDict(
        env_prefix="DEVPULSE_", env_file=".env", extra="ignore", frozen=True
    )

    database_url: SecretStr | None = None
    owner_id: str = Field(default="local", min_length=1)
    portfolio_repository: str | None = Field(default=None, pattern=r"^[\w.-]+/[\w.-]+$")
    portfolio_token: SecretStr | None = None
    portfolio_base_branch: str = Field(default="main", min_length=1)
    timezone: str = Field(default="UTC", min_length=1)
    rasterizer: str = Field(default="playwright", min_length=1)
    publish_max_per_day: int = Field(default=1, ge=1, le=HARD_MAX_PER_DAY)
    publish_max_posts: int = Field(default=3, ge=1, le=MAX_POSTS_PER_PUBLICATION)
    auto_approve: bool = False
    publish_at: time = time(15, 30)
    tick_seconds: int = Field(default=60, ge=5, le=3600)
    analysis_retry_minutes: int = Field(default=30, ge=0, le=1440)
    hide_links: bool = False
    portfolio_app_client_id: str | None = None
    portfolio_app_private_key: SecretStr | None = None
    portfolio_app_private_key_file: str | None = None
    linkedin_client_id: str | None = None
    linkedin_client_secret: SecretStr | None = None
    linkedin_access_token: SecretStr | None = None
    linkedin_member_id: str | None = None
    linkedin_token_expires: date | None = None
    linkedin_from: date | None = None
    linkedin_link_url: str | None = None
    linkedin_version: str = Field(default="202611", pattern=r"^\d{6}$")
    notify_repository: str | None = Field(default=None, pattern=r"^[\w.-]+/[\w.-]+$")

    @field_validator(
        "portfolio_app_client_id",
        "portfolio_app_private_key",
        "portfolio_app_private_key_file",
        mode="before",
    )
    @classmethod
    def blank_app_setting_means_not_set(cls, value: object) -> object:
        return None if value == "" else value

    @field_validator(
        "linkedin_client_id",
        "linkedin_client_secret",
        "linkedin_access_token",
        "linkedin_member_id",
        "linkedin_token_expires",
        "linkedin_from",
        "linkedin_link_url",
        mode="before",
    )
    @classmethod
    def blank_linkedin_setting_means_not_set(cls, value: object) -> object:
        return None if value == "" else value

    @field_validator(
        "database_url",
        "portfolio_token",
        "portfolio_repository",
        "notify_repository",
        mode="before",
    )
    @classmethod
    def blank_means_not_set(cls, value: object) -> object:
        return None if value == "" else value

    @field_validator("timezone")
    @classmethod
    def known_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as error:
            raise ValueError(
                f"{value!r} is not a known timezone, for example Africa/Johannesburg"
            ) from error
        return value

    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)
