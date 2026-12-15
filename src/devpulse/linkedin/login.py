import hmac
import os
import secrets
import subprocess
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import cast
from urllib.parse import parse_qs, quote, urlencode, urlsplit

import httpx

AUTHORIZE_URL = "https://www.linkedin.com/oauth/v2/authorization"
TOKEN_URL = "https://www.linkedin.com/oauth/v2/accessToken"
USERINFO_URL = "https://api.linkedin.com/v2/userinfo"
REDIRECT_PORT = 8765
REDIRECT_URI = f"http://localhost:{REDIRECT_PORT}/callback"
SCOPES = "openid profile w_member_social"
MAX_READ_CHARS = 2000
MAX_MESSAGE_CHARS = 300
EARLY_DAYS = 1


class LoginError(Exception):
    """Signing in to LinkedIn did not work. The message never holds a secret."""


@dataclass(frozen=True)
class Grant:
    access_token: str
    expires_in: int


def _describe(response: httpx.Response, hidden: Sequence[str]) -> str:
    text = response.text[:MAX_READ_CHARS]
    for value in hidden:
        if value:
            text = text.replace(value, "***")
    return f"LinkedIn answered {response.status_code}: {' '.join(text.split())[:MAX_MESSAGE_CHARS]}"


def authorization_url(client_id: str, state: str, *, redirect_uri: str = REDIRECT_URI) -> str:
    query = urlencode(
        {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "state": state,
            "scope": SCOPES,
        },
        quote_via=quote,
    )
    return f"{AUTHORIZE_URL}?{query}"


def _code_from_query(query: Mapping[str, str], state: str) -> str:
    if "error" in query:
        raise LoginError(f"LinkedIn did not allow access: {query['error'][:100]}")
    if not hmac.compare_digest(query.get("state", ""), state):
        raise LoginError("the state in the answer does not match, so it was ignored")
    code = query.get("code", "")
    if not code:
        raise LoginError("the answer held no code")
    return code


def code_from_redirect(text: str, state: str) -> str:
    """Read the code from the address the browser ended on, or from its query part alone."""
    value = text.strip()
    query = urlsplit(value).query if "://" in value else value.lstrip("?")
    pairs = {key: values[0] for key, values in parse_qs(query).items()}
    return _code_from_query(pairs, state)


class _Server(HTTPServer):
    result: dict[str, str] | None = None


class _Handler(BaseHTTPRequestHandler):
    def log_request(self, code: int | str = "-", size: int | str = "-") -> None:
        return None

    def do_GET(self) -> None:
        parts = urlsplit(self.path)
        if parts.path != "/callback":
            self.send_error(404)
            return
        server = cast(_Server, self.server)
        server.result = {key: values[0] for key, values in parse_qs(parts.query).items()}
        body = b"DevPulse received the answer from LinkedIn. You can close this tab."
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def serve_for_code(
    state: str,
    *,
    port: int = REDIRECT_PORT,
    timeout: float = 300.0,
    ready: Callable[[int], None] | None = None,
) -> str:
    """Wait on this machine for LinkedIn to send the browser back, and return the code."""
    try:
        server = _Server(("127.0.0.1", port), _Handler)
    except OSError as error:
        raise LoginError(
            f"could not listen on port {port} ({error.strerror}); try login --paste"
        ) from None
    with server:
        if ready is not None:
            ready(server.server_port)
        deadline = time.monotonic() + timeout
        while server.result is None and time.monotonic() < deadline:
            server.timeout = 0.5
            server.handle_request()
        result = server.result
    if result is None:
        raise LoginError("no answer came back from LinkedIn in time")
    return _code_from_query(result, state)


def exchange_code(
    http: httpx.Client,
    client_id: str,
    client_secret: str,
    code: str,
    *,
    redirect_uri: str = REDIRECT_URI,
) -> Grant:
    try:
        response = http.post(
            TOKEN_URL,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
            },
        )
    except httpx.HTTPError as error:
        raise LoginError(f"could not reach LinkedIn: {type(error).__name__}") from None
    if response.status_code >= 300:
        raise LoginError(_describe(response, [client_secret, code]))
    try:
        body = response.json()
        return Grant(str(body["access_token"]), int(body["expires_in"]))
    except (ValueError, KeyError, TypeError):
        raise LoginError("LinkedIn's answer held no access token") from None


def fetch_member_id(http: httpx.Client, access_token: str) -> str:
    try:
        response = http.get(USERINFO_URL, headers={"Authorization": f"Bearer {access_token}"})
    except httpx.HTTPError as error:
        raise LoginError(f"could not reach LinkedIn: {type(error).__name__}") from None
    if response.status_code >= 300:
        raise LoginError(_describe(response, [access_token]))
    try:
        member = str(response.json()["sub"])
    except (ValueError, KeyError, TypeError):
        raise LoginError("LinkedIn's answer held no member id") from None
    if not member:
        raise LoginError("LinkedIn's answer held no member id")
    return member


def update_env_file(path: Path, values: Mapping[str, str]) -> None:
    """Set KEY=value lines in an env file, keeping every other line, readable by the owner only."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    written: set[str] = set()
    result: list[str] = []
    for line in lines:
        key = line.split("=", 1)[0].strip()
        if "=" in line and not line.lstrip().startswith("#") and key in values:
            result.append(f"{key}={values[key]}")
            written.add(key)
        else:
            result.append(line)
    result += [f"{key}={value}" for key, value in values.items() if key not in written]
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write("\n".join(result) + "\n")
    path.chmod(0o600)


def git_ignores(path: Path) -> bool:
    try:
        done = subprocess.run(
            ["git", "check-ignore", "-q", str(path)],
            cwd=path.parent,
            capture_output=True,
            check=False,
        )
    except OSError:
        return False
    return done.returncode == 0


def sign_in(
    *,
    client_id: str,
    client_secret: str,
    env_path: Path,
    get_code: Callable[[str, str], str],
    http: httpx.Client,
    now: datetime,
    ignored: Callable[[Path], bool] = git_ignores,
) -> tuple[str, ...]:
    """Sign in once and save the token, the member id and the expiry date to the env file."""
    if not ignored(env_path):
        raise LoginError(f"{env_path.name} is not ignored by git, so no token was saved")
    state = secrets.token_urlsafe(24)
    code = get_code(authorization_url(client_id, state), state)
    grant = exchange_code(http, client_id, client_secret, code)
    member = fetch_member_id(http, grant.access_token)
    expires = (now + timedelta(seconds=grant.expires_in) - timedelta(days=EARLY_DAYS)).date()
    update_env_file(
        env_path,
        {
            "DEVPULSE_LINKEDIN_ACCESS_TOKEN": grant.access_token,
            "DEVPULSE_LINKEDIN_MEMBER_ID": member,
            "DEVPULSE_LINKEDIN_TOKEN_EXPIRES": expires.isoformat(),
        },
    )
    return (
        f"signed in; the access token is treated as expiring on {expires.isoformat()}",
        f"saved the token, the member id and the expiry date to {env_path.name}",
    )
