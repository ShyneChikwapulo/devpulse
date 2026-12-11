import re
from urllib.parse import quote

import httpx

API_URL = "https://api.github.com"
_REPOSITORY = re.compile(r"^[\w.-]+/[\w.-]+$")


class GitHubError(RuntimeError):
    """Raised when GitHub cannot be read. These failures are worth retrying later."""

    transient = True


def describe_failure(response: httpx.Response, what: str, *, authenticated: bool) -> str:
    """Say what GitHub answered, with its own explanation and a hint when a limit was reached."""
    message = f"GitHub returned {response.status_code} for {what}"
    try:
        body = response.json()
    except ValueError:
        body = None
    detail = body.get("message") if isinstance(body, dict) else None
    if isinstance(detail, str) and detail.strip():
        message += f": {' '.join(detail.split())[:200]}"
    if response.headers.get("x-ratelimit-remaining") == "0" or "rate limit" in message.lower():
        if authenticated:
            message += ". The rate limit was reached and resets within the hour"
        else:
            message += ". Set DEVPULSE_GITHUB_TOKEN, because a token raises the limit"
    return message


class GitHubContentsReader:
    """Reads files of one repository at a given commit through the GitHub contents API.

    A missing file raises FileNotFoundError. Anything else that goes wrong raises GitHubError,
    so that a transient failure is never mistaken for a permanent problem with a file.
    Public repositories work without a token but are limited to 60 requests an hour per address.
    """

    def __init__(
        self,
        repository: str,
        *,
        token: str | None = None,
        client: httpx.Client | None = None,
        api_url: str = API_URL,
    ) -> None:
        if not _REPOSITORY.match(repository):
            raise ValueError(f"{repository!r} is not an owner/name repository")
        self._repository = repository
        self._api_url = api_url.rstrip("/")
        self._client = client or httpx.Client(timeout=10.0)
        self._headers = {
            "Accept": "application/vnd.github.raw+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "devpulse",
        }
        if token:
            self._headers["Authorization"] = f"Bearer {token}"

    def read_text(self, path: str, ref: str) -> str:
        url = f"{self._api_url}/repos/{self._repository}/contents/{quote(path, safe='/')}"
        try:
            response = self._client.get(url, params={"ref": ref}, headers=self._headers)
        except httpx.HTTPError as error:
            raise GitHubError(f"could not reach GitHub for {path}: {error}") from error
        if response.status_code == 404:
            raise FileNotFoundError(path)
        if response.status_code != 200:
            raise GitHubError(
                describe_failure(response, path, authenticated="Authorization" in self._headers)
            )
        try:
            return response.content.decode("utf-8")
        except UnicodeDecodeError as error:
            raise GitHubError(f"{path} is not UTF-8 text") from error
