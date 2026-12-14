from pathlib import Path

import httpx

from devpulse.publish.app_auth import GitHubAppToken
from devpulse.publish.settings import PublishSettings
from devpulse.publish.tokens import StaticToken, TokenSource


class AuthConfigError(ValueError):
    """The portfolio credentials are set up wrongly. The message says what to change."""


def _private_key(settings: PublishSettings) -> str | None:
    if settings.portfolio_app_private_key_file:
        path = Path(settings.portfolio_app_private_key_file).expanduser()
        try:
            return path.read_text(encoding="utf-8")
        except OSError as error:
            raise AuthConfigError(
                f"cannot read the app's private key file {path}: {error.strerror}"
            ) from error
    if settings.portfolio_app_private_key:
        return settings.portfolio_app_private_key.get_secret_value()
    return None


def build_token_source(
    settings: PublishSettings, *, http_client: httpx.Client | None = None
) -> TokenSource | None:
    """The credentials for the portfolio: the GitHub App if it is set up, else the token.

    Returns None when there is no repository or no credential at all. A GitHub App that is only
    half set up is an error, and not a silent fall back to the token.
    """
    repository = settings.portfolio_repository
    if repository is None:
        return None
    key = _private_key(settings)
    client_id = settings.portfolio_app_client_id
    if client_id or key:
        if not (client_id and key):
            raise AuthConfigError(
                "the GitHub App needs both DEVPULSE_PORTFOLIO_APP_CLIENT_ID and a private key "
                "(DEVPULSE_PORTFOLIO_APP_PRIVATE_KEY or DEVPULSE_PORTFOLIO_APP_PRIVATE_KEY_FILE)"
            )
        try:
            return GitHubAppToken(client_id, key, repository, client=http_client)
        except ValueError as error:
            raise AuthConfigError(str(error)) from error
    if settings.portfolio_token:
        return StaticToken(settings.portfolio_token.get_secret_value())
    return None
