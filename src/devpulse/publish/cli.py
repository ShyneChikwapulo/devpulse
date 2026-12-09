import argparse
import sys
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

import httpx
from pydantic import ValidationError

from devpulse.db.engine import create_db_engine, session_factory
from devpulse.publish.bundle import build_bundle
from devpulse.publish.errors import PublishError
from devpulse.publish.github import PortfolioRepository
from devpulse.publish.settings import PublishSettings
from devpulse.render.png import Rasterizer, get_rasterizer
from devpulse.review import service
from devpulse.review.service import ReviewError


class ConfigurationError(Exception):
    """A setting is missing or wrong. The message says which."""


def _files(
    settings: PublishSettings,
    args: argparse.Namespace,
    *,
    now: datetime | None,
    rasterizer: Rasterizer | None,
) -> int:
    if settings.database_url is None:
        raise ConfigurationError("set DEVPULSE_DATABASE_URL to the database DevPulse uses")
    try:
        chosen = rasterizer or get_rasterizer(settings.rasterizer)
    except ValueError as error:
        raise ConfigurationError(str(error)) from error
    sessions = session_factory(create_db_engine(settings.database_url.get_secret_value()))
    with sessions() as session:
        detail = service.get_post(session, settings.owner_id, args.post_id)
    if detail.analysis is None or detail.analysis.result is None:
        raise ReviewError(f"post {args.post_id} has no analysis result to publish")
    moment = now or datetime.now(settings.zone()).replace(microsecond=0)
    bundle = build_bundle(detail.event, detail.analysis.result, moment, chosen)
    out: Path = args.out
    print(f"post {detail.id} is {detail.status}. This is a preview only; nothing was published.")
    for file in bundle.files:
        target = out / file.path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(file.content)
        print(f"{file.path}  {len(file.content)} bytes")
    print(f"files written under {out}")
    return 0


def _check(
    settings: PublishSettings, args: argparse.Namespace, *, http_client: httpx.Client | None
) -> int:
    if settings.portfolio_repository is None or settings.portfolio_token is None:
        raise ConfigurationError("set DEVPULSE_PORTFOLIO_REPOSITORY and DEVPULSE_PORTFOLIO_TOKEN")
    repository = PortfolioRepository(
        settings.portfolio_repository,
        settings.portfolio_token.get_secret_value(),
        client=http_client,
    )
    for line in repository.check_access(settings.portfolio_base_branch, write=args.write):
        print(line)
    return 0


def main(
    argv: Sequence[str] | None = None,
    *,
    now: datetime | None = None,
    rasterizer: Rasterizer | None = None,
    http_client: httpx.Client | None = None,
) -> int:
    parser = argparse.ArgumentParser(prog="devpulse.publish", description="Publish DevPulse posts.")
    commands = parser.add_subparsers(dest="command", required=True)
    files = commands.add_parser("files", help="write a post's files into a folder to look at")
    files.add_argument("post_id", type=int)
    files.add_argument("--out", type=Path, default=Path("out/publish"))
    check = commands.add_parser("check", help="check that the portfolio token works")
    check.add_argument("--write", action="store_true", help="also make and delete a test branch")
    args = parser.parse_args(argv)
    try:
        settings = PublishSettings()
    except ValidationError as error:
        print(f"configuration error: {error}", file=sys.stderr)
        return 2
    try:
        if args.command == "files":
            return _files(settings, args, now=now, rasterizer=rasterizer)
        return _check(settings, args, http_client=http_client)
    except ConfigurationError as error:
        print(f"configuration error: {error}", file=sys.stderr)
        return 2
    except (PublishError, ReviewError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
