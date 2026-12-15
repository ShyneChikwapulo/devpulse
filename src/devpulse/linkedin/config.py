import httpx

from devpulse.linkedin.client import LinkedInClient
from devpulse.publish.settings import PublishSettings


class LinkedInConfigError(ValueError):
    """The LinkedIn settings are incomplete."""


def build_linkedin(
    settings: PublishSettings, *, client: httpx.Client | None = None
) -> LinkedInClient | None:
    """A client when LinkedIn is configured, None when it is not used at all.

    Half a configuration is an error, and so is a token without a start date, so that posts
    which are already live are never sent to LinkedIn by surprise.
    """
    token = settings.linkedin_access_token
    member = settings.linkedin_member_id
    if token is None and member is None:
        return None
    if token is None:
        raise LinkedInConfigError("DEVPULSE_LINKEDIN_ACCESS_TOKEN is missing")
    if member is None:
        raise LinkedInConfigError("DEVPULSE_LINKEDIN_MEMBER_ID is missing")
    if settings.linkedin_from is None:
        raise LinkedInConfigError(
            "set DEVPULSE_LINKEDIN_FROM to the first day whose merged pull requests may go to "
            "LinkedIn, so that posts which are already live are not posted"
        )
    return LinkedInClient(
        token.get_secret_value(), member, version=settings.linkedin_version, client=client
    )
