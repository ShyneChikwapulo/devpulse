import argparse
import getpass
import sys
import webbrowser
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path

import httpx
from pydantic import ValidationError

from devpulse.linkedin.login import (
    LoginError,
    code_from_redirect,
    git_ignores,
    serve_for_code,
    sign_in,
)
from devpulse.publish.settings import PublishSettings

GetCode = Callable[[str, str], str]


def _login(
    args: argparse.Namespace,
    settings: PublishSettings,
    *,
    http_client: httpx.Client | None,
    now: datetime,
    get_code: GetCode | None,
    ignored: Callable[[Path], bool],
) -> int:
    if settings.linkedin_client_id is None or settings.linkedin_client_secret is None:
        print(
            "configuration error: set DEVPULSE_LINKEDIN_CLIENT_ID and "
            "DEVPULSE_LINKEDIN_CLIENT_SECRET in .env",
            file=sys.stderr,
        )
        return 2

    def ask(url: str, state: str) -> str:
        print("Open this address in your browser and allow access:")
        print(url)
        if args.paste:
            pasted = getpass.getpass("Paste the address the browser ended on (hidden): ")
            return code_from_redirect(pasted, state)
        webbrowser.open(url)
        print("Waiting for LinkedIn to send the browser back to this computer...")
        return serve_for_code(state)

    try:
        lines = sign_in(
            client_id=settings.linkedin_client_id,
            client_secret=settings.linkedin_client_secret.get_secret_value(),
            env_path=Path(args.env_file),
            get_code=get_code or ask,
            http=http_client or httpx.Client(timeout=30.0),
            now=now,
            ignored=ignored,
        )
    except LoginError as error:
        print(f"sign in failed: {error}", file=sys.stderr)
        return 1
    for line in lines:
        print(line)
    return 0


def main(
    argv: Sequence[str] | None = None,
    *,
    http_client: httpx.Client | None = None,
    now: datetime | None = None,
    get_code: GetCode | None = None,
    ignored: Callable[[Path], bool] = git_ignores,
) -> int:
    parser = argparse.ArgumentParser(prog="devpulse.linkedin", description="LinkedIn publishing.")
    commands = parser.add_subparsers(dest="command", required=True)
    login = commands.add_parser("login", help="sign in once and save the access token")
    login.add_argument("--env-file", default=".env", help="where to save it, default .env")
    login.add_argument(
        "--paste", action="store_true", help="paste the redirect address instead of listening"
    )
    args = parser.parse_args(argv)
    try:
        settings = PublishSettings()
    except ValidationError as error:
        print(f"configuration error: {error}", file=sys.stderr)
        return 2
    return _login(
        args,
        settings,
        http_client=http_client,
        now=now or datetime.now().astimezone(),
        get_code=get_code,
        ignored=ignored,
    )
