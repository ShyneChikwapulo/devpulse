import re
import time
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Any

import httpx
import jwt

from devpulse.publish.errors import (
    PublishError,
    PublishRateLimited,
    PublishRejected,
    PublishUnavailable,
)

DEFAULT_API_URL = "https://api.github.com"
API_VERSION = "2022-11-28"
JWT_BACKDATE_SECONDS = 60
JWT_LIFETIME_SECONDS = 540
REFRESH_MARGIN_SECONDS = 300.0
MAX_MESSAGE_CHARS = 300
MAX_READ_CHARS = 2000
_REPOSITORY = re.compile(r"^[\w.-]+/[\w.-]+$")


class GitHubAppToken:
    """Credentials for one repository from a GitHub App, made when needed.

    A short-lived JWT is signed with the app's private key. It finds the app's installation on
    the repository once, and is traded for an installation token that is limited to that one
    repository and to the two permissions DevPulse needs. The token is kept until shortly
    before it expires. Every token and JWT that was made is removed from error messages, and the
    private key is never part of a message.
    """

    def __init__(
        self,
        client_id: str,
        private_key: str,
        repository: str,
        *,
        client: httpx.Client | None = None,
        api_url: str = DEFAULT_API_URL,
        clock: Callable[[], float] = time.time,
        margin_seconds: float = REFRESH_MARGIN_SECONDS,
        timeout_seconds: float = 30.0,
    ) -> None:
        if not client_id.strip():
            raise ValueError("a GitHub App client id is required")
        if "BEGIN" not in private_key or "PRIVATE KEY" not in private_key:
            raise ValueError("the private key must be the PEM text of the app's key")
        if _REPOSITORY.match(repository) is None:
            raise ValueError("the repository must look like owner/name")
        self._client_id = client_id.strip()
        self._private_key = private_key
        self._owner, self._name = repository.split("/")
        self._api_url = api_url.rstrip("/")
        self._client = client or httpx.Client(timeout=timeout_seconds)
        self._clock = clock
        self._margin = margin_seconds
        self._installation: int | None = None
        self._token: str | None = None
        self._expires_at = 0.0
        self._seen: list[str] = []

    def token(self) -> str:
        now = self._clock()
        if self._token is not None and now < self._expires_at - self._margin:
            return self._token
        signed = self._sign(now)
        if self._installation is None:
            self._installation = self._find_installation(signed)
        self._token, self._expires_at = self._mint(signed, self._installation)
        self._seen.append(self._token)
        return self._token

    def secrets(self) -> Sequence[str]:
        return tuple(self._seen)

    def description(self) -> str:
        if self._installation is None:
            return "a GitHub App"
        return f"a GitHub App (installation {self._installation})"

    def _sign(self, now: float) -> str:
        claims = {
            "iat": int(now) - JWT_BACKDATE_SECONDS,
            "exp": int(now) + JWT_LIFETIME_SECONDS,
            "iss": self._client_id,
        }
        try:
            signed = jwt.encode(claims, self._private_key, algorithm="RS256")
        except Exception as error:
            raise PublishRejected(
                "the GitHub App's private key could not sign a token. "
                "It must be the PEM text of the key that GitHub gave"
            ) from error
        self._seen.append(signed)
        return signed

    def _request(self, method: str, path: str, signed: str, *, json: Any = None) -> httpx.Response:
        headers = {
            "Authorization": f"Bearer {signed}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": API_VERSION,
        }
        try:
            response = self._client.request(
                method, f"{self._api_url}{path}", headers=headers, json=json
            )
        except httpx.TransportError as error:
            raise PublishUnavailable(f"could not reach GitHub: {type(error).__name__}") from error
        if response.status_code >= 400:
            raise self._error_for(response)
        return response

    @staticmethod
    def _json(response: httpx.Response) -> Any:
        try:
            return response.json()
        except ValueError as error:
            raise PublishUnavailable("GitHub returned a response that is not JSON") from error

    def _find_installation(self, signed: str) -> int:
        path = f"/repos/{self._owner}/{self._name}/installation"
        data = self._json(self._request("GET", path, signed))
        number = data.get("id") if isinstance(data, dict) else None
        if not isinstance(number, int) or isinstance(number, bool):
            raise PublishUnavailable("GitHub returned an unexpected installation")
        return number

    def _mint(self, signed: str, installation: int) -> tuple[str, float]:
        body = {
            "repositories": [self._name],
            "permissions": {"contents": "write", "pull_requests": "write"},
        }
        path = f"/app/installations/{installation}/access_tokens"
        data = self._json(self._request("POST", path, signed, json=body))
        value = data.get("token") if isinstance(data, dict) else None
        expires = data.get("expires_at") if isinstance(data, dict) else None
        if not isinstance(value, str) or not value or not isinstance(expires, str):
            raise PublishUnavailable("GitHub did not return an installation token")
        try:
            expiry = datetime.fromisoformat(expires).timestamp()
        except ValueError as error:
            raise PublishUnavailable("GitHub returned an unreadable token expiry") from error
        return value, expiry

    def _message(self, response: httpx.Response) -> str:
        try:
            body = response.json()
        except ValueError:
            return response.text[:MAX_READ_CHARS]
        message = body.get("message") if isinstance(body, dict) else None
        if isinstance(message, str) and message:
            return message[:MAX_READ_CHARS]
        return response.text[:MAX_READ_CHARS]

    def _retry_after(self, response: httpx.Response) -> float | None:
        value = response.headers.get("retry-after", "").strip()
        if value.isdigit():
            return float(value)
        reset = response.headers.get("x-ratelimit-reset", "").strip()
        if reset.isdigit():
            return max(float(reset) - self._clock(), 1.0)
        return None

    def _error_for(self, response: httpx.Response) -> PublishError:
        status = response.status_code
        detail = self._message(response)
        for secret in self._seen:
            detail = detail.replace(secret, "[token]")
        text = f"GitHub returned {status}: {detail[:MAX_MESSAGE_CHARS]}"
        limited = response.headers.get("x-ratelimit-remaining") == "0" or (
            "rate limit" in detail.lower()
        )
        if status == 429 or (status == 403 and limited):
            return PublishRateLimited(text, self._retry_after(response))
        if status == 401:
            return PublishRejected(
                f"{text}. Check the client id, that the private key belongs to the app "
                "and that this machine's clock is right"
            )
        if status == 404:
            return PublishRejected(
                f"{text}. The app may not be installed on the repository, or the client id "
                "and private key may belong to different apps"
            )
        if status == 408 or status >= 500:
            return PublishUnavailable(text)
        return PublishRejected(text)
