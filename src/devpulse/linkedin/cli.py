import argparse
import getpass
import sys
import webbrowser
from collections import Counter
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path

import httpx
from pydantic import ValidationError
from sqlalchemy.orm import Session, sessionmaker

from devpulse.db.engine import create_db_engine, session_factory
from devpulse.db.models import DeliveryStatus
from devpulse.linkedin.check import run_check
from devpulse.linkedin.client import LinkedInClient, LinkedInError
from devpulse.linkedin.login import (
    LoginError,
    code_from_redirect,
    git_ignores,
    serve_for_code,
    sign_in,
)
from devpulse.linkedin.store import list_deliveries, resolve_uncertain
from devpulse.publish.errors import PublishRejected
from devpulse.publish.settings import PublishSettings

GetCode = Callable[[str, str], str]
MAX_DETAIL_CHARS = 200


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


def _check(
    args: argparse.Namespace,
    settings: PublishSettings,
    *,
    http_client: httpx.Client | None,
    now: datetime,
    input_fn: Callable[[str], str] | None,
) -> int:
    token = settings.linkedin_access_token
    member = settings.linkedin_member_id
    if token is None or member is None:
        print(
            "configuration error: set DEVPULSE_LINKEDIN_ACCESS_TOKEN and "
            "DEVPULSE_LINKEDIN_MEMBER_ID, which the login command saves",
            file=sys.stderr,
        )
        return 2
    http = http_client or httpx.Client(timeout=30.0)
    client = LinkedInClient(
        token.get_secret_value(), member, version=settings.linkedin_version, client=http
    )
    try:
        ok = run_check(
            client=client,
            http=http,
            token=token.get_secret_value(),
            member_id=member,
            expires=settings.linkedin_token_expires,
            today=now.astimezone(settings.zone()).date(),
            write=args.write,
            public=args.public,
            images=args.images,
            say=print,
            wait=input_fn or input,
        )
    except (LoginError, LinkedInError) as error:
        print(f"check failed: {error}", file=sys.stderr)
        return 1
    return 0 if ok else 1


def _sessions(settings: PublishSettings) -> sessionmaker[Session] | None:
    if settings.database_url is None:
        print("configuration error: set DEVPULSE_DATABASE_URL", file=sys.stderr)
        return None
    return session_factory(create_db_engine(settings.database_url.get_secret_value()))


def _status(settings: PublishSettings) -> int:
    sessions = _sessions(settings)
    if sessions is None:
        return 2
    with sessions() as session:
        records = list_deliveries(session, settings.owner_id)
    if not records:
        print("no posts have been queued for LinkedIn")
        return 0
    counts = Counter(item.status for item in records)
    summary = ", ".join(
        f"{counts[item.value]} {item.value}" for item in DeliveryStatus if counts[item.value]
    )
    print(f"LinkedIn posts: {summary}")
    for record in records:
        if record.status == DeliveryStatus.SENT.value:
            continue
        detail = f" ({record.last_error[:MAX_DETAIL_CHARS]})" if record.last_error else ""
        print(f"post {record.post_id}: {record.status} after {record.attempts} attempt(s){detail}")
    return 0


def _resolve(args: argparse.Namespace, settings: PublishSettings, now: datetime) -> int:
    sessions = _sessions(settings)
    if sessions is None:
        return 2
    with sessions() as session:
        found = [
            item
            for item in list_deliveries(session, settings.owner_id)
            if item.post_id == args.post_id
        ]
    if not found:
        print(f"no LinkedIn delivery for post {args.post_id}", file=sys.stderr)
        return 1
    try:
        with sessions.begin() as session:
            resolve_uncertain(session, settings.owner_id, found[0].id, sent=args.sent, now=now)
    except PublishRejected as error:
        print(f"could not resolve it: {error}", file=sys.stderr)
        return 1
    if args.sent:
        print(f"post {args.post_id} is recorded as sent")
    else:
        print(f"post {args.post_id} will be tried again on the next tick")
    return 0


def main(
    argv: Sequence[str] | None = None,
    *,
    http_client: httpx.Client | None = None,
    now: datetime | None = None,
    get_code: GetCode | None = None,
    ignored: Callable[[Path], bool] = git_ignores,
    input_fn: Callable[[str], str] | None = None,
) -> int:
    parser = argparse.ArgumentParser(prog="devpulse.linkedin", description="LinkedIn publishing.")
    commands = parser.add_subparsers(dest="command", required=True)
    login = commands.add_parser("login", help="sign in once and save the access token")
    login.add_argument("--env-file", default=".env", help="where to save it, default .env")
    login.add_argument(
        "--paste", action="store_true", help="paste the redirect address instead of listening"
    )
    check = commands.add_parser("check", help="check the token, and optionally post a test post")
    check.add_argument(
        "--write", action="store_true", help="post a test post, show it, then delete it"
    )
    check.add_argument(
        "--public", action="store_true", help="make the test post public, not connections only"
    )
    check.add_argument(
        "--images",
        type=int,
        choices=range(1, 21),
        metavar="N",
        default=1,
        help="how many images the test post carries, 1 to 20",
    )
    commands.add_parser("status", help="show the posts queued for LinkedIn")
    resolve = commands.add_parser("resolve", help="settle a post whose outcome was uncertain")
    resolve.add_argument("post_id", type=int)
    outcome = resolve.add_mutually_exclusive_group(required=True)
    outcome.add_argument("--sent", action="store_true", help="it did appear on LinkedIn")
    outcome.add_argument("--retry", action="store_true", help="it did not appear, send it again")
    args = parser.parse_args(argv)
    try:
        settings = PublishSettings()
    except ValidationError as error:
        print(f"configuration error: {error}", file=sys.stderr)
        return 2
    moment = now or datetime.now().astimezone()
    if args.command == "login":
        return _login(
            args, settings, http_client=http_client, now=moment, get_code=get_code, ignored=ignored
        )
    if args.command == "check":
        return _check(args, settings, http_client=http_client, now=moment, input_fn=input_fn)
    if args.command == "status":
        return _status(settings)
    return _resolve(args, settings, moment)
