import argparse
import sys
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

import httpx
from pydantic import ValidationError
from sqlalchemy.orm import Session, sessionmaker

from devpulse.db.engine import create_db_engine, session_factory
from devpulse.publish.auth import AuthConfigError, build_token_source
from devpulse.publish.bundle import build_bundle
from devpulse.publish.errors import PublishError
from devpulse.publish.github import PortfolioRepository
from devpulse.publish.refresh import run_refresh
from devpulse.publish.runner import run_publish, sync_publications
from devpulse.publish.settings import MAX_POSTS_PER_PUBLICATION, PublishSettings
from devpulse.publish.store import abandon_publication, list_publications
from devpulse.render.png import Rasterizer, get_rasterizer
from devpulse.review import service
from devpulse.review.service import ReviewError


class ConfigurationError(Exception):
    """A setting is missing or wrong. The message says which."""


def _sessions(settings: PublishSettings) -> sessionmaker[Session]:
    if settings.database_url is None:
        raise ConfigurationError("set DEVPULSE_DATABASE_URL to the database DevPulse uses")
    return session_factory(create_db_engine(settings.database_url.get_secret_value()))


MISSING_PORTFOLIO_SETTINGS = (
    "set DEVPULSE_PORTFOLIO_REPOSITORY and either DEVPULSE_PORTFOLIO_TOKEN or the GitHub App "
    "settings DEVPULSE_PORTFOLIO_APP_CLIENT_ID and DEVPULSE_PORTFOLIO_APP_PRIVATE_KEY"
)


def _repository(settings: PublishSettings, http_client: httpx.Client | None) -> PortfolioRepository:
    try:
        source = build_token_source(settings, http_client=http_client)
    except AuthConfigError as error:
        raise ConfigurationError(str(error)) from error
    if settings.portfolio_repository is None or source is None:
        raise ConfigurationError(MISSING_PORTFOLIO_SETTINGS)
    return PortfolioRepository(settings.portfolio_repository, source, client=http_client)


def _rasterizer(settings: PublishSettings, given: Rasterizer | None) -> Rasterizer:
    try:
        return given or get_rasterizer(settings.rasterizer)
    except ValueError as error:
        raise ConfigurationError(str(error)) from error


def _files(
    settings: PublishSettings,
    args: argparse.Namespace,
    *,
    now: datetime | None,
    rasterizer: Rasterizer | None,
) -> int:
    sessions = _sessions(settings)
    chosen = _rasterizer(settings, rasterizer)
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
    settings: PublishSettings, args: argparse.Namespace, http_client: httpx.Client | None
) -> int:
    repository = _repository(settings, http_client)
    for line in repository.check_access(settings.portfolio_base_branch, write=args.write):
        print(line)
    print(f"authenticated with {repository.credentials}")
    return 0


def _publish(
    settings: PublishSettings,
    args: argparse.Namespace,
    *,
    now: datetime | None,
    rasterizer: Rasterizer | None,
    http_client: httpx.Client | None,
) -> int:
    sessions = _sessions(settings)
    repository = _repository(settings, http_client)
    chosen = _rasterizer(settings, rasterizer)
    limit = args.max_posts if args.max_posts is not None else settings.publish_max_posts
    if not 1 <= limit <= MAX_POSTS_PER_PUBLICATION:
        raise ConfigurationError(f"--max-posts must be between 1 and {MAX_POSTS_PER_PUBLICATION}")
    zone = settings.zone()
    report = run_publish(
        sessions,
        repository,
        chosen,
        owner_id=settings.owner_id,
        base_branch=settings.portfolio_base_branch,
        zone=zone,
        now=now or datetime.now(zone).replace(microsecond=0),
        max_posts=limit,
        max_per_day=settings.publish_max_per_day,
        force=args.force,
    )
    for line in report.lines:
        print(line)
    return 0


def _refresh(
    settings: PublishSettings,
    args: argparse.Namespace,
    *,
    rasterizer: Rasterizer | None,
    http_client: httpx.Client | None,
) -> int:
    sessions = _sessions(settings)
    repository = _repository(settings, http_client)
    chosen = _rasterizer(settings, rasterizer)
    report = run_refresh(
        sessions,
        repository,
        chosen,
        owner_id=settings.owner_id,
        base_branch=settings.portfolio_base_branch,
        zone=settings.zone(),
        post_ids=set(args.posts) if args.posts else None,
        dry_run=args.dry_run,
    )
    for line in report.lines:
        print(line)
    return 0


def _sync(settings: PublishSettings, http_client: httpx.Client | None) -> int:
    sessions = _sessions(settings)
    repository = _repository(settings, http_client)
    results = sync_publications(sessions, repository, settings.owner_id)
    if not results:
        print("no open pull requests")
    for result in results:
        print(
            f"publication {result.publication_id}: "
            f"pull request #{result.pull_number} is {result.state}"
        )
        for post_id, status in result.posts:
            print(f"  post {post_id} is now {status}")
    return 0


def _status(settings: PublishSettings) -> int:
    sessions = _sessions(settings)
    with sessions() as session:
        records = list_publications(session, settings.owner_id)
    if not records:
        print("no publications")
        return 0
    zone = settings.zone()
    for record in records:
        number = f"#{record.pr_number}" if record.pr_number is not None else "-"
        opened = record.opened_at.astimezone(zone).strftime("%Y-%m-%d %H:%M")
        print(f"{record.id:>4}  {record.status:<8} {number:<5} {opened}  {record.title}")
        if record.pr_url:
            print(f"      {record.pr_url}")
        for post in record.posts:
            print(
                f"      post {post.post_id}  {post.event.problem_key}  {post.event.problem.title}"
            )
    return 0


def _abandon(settings: PublishSettings, args: argparse.Namespace) -> int:
    sessions = _sessions(settings)
    with sessions.begin() as session:
        changed = abandon_publication(session, settings.owner_id, args.publication_id)
    print(f"publication {args.publication_id} abandoned")
    for post_id, status in sorted(changed.items()):
        print(f"  post {post_id} is now {status}")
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
    publish = commands.add_parser("publish", help="open a pull request for the approved posts")
    publish.add_argument("--max-posts", type=int, help="most posts in one pull request")
    publish.add_argument("--force", action="store_true", help="allow one more than the daily limit")
    refresh = commands.add_parser(
        "refresh", help="redraw the cards of published posts with the current design"
    )
    refresh.add_argument("--post", type=int, action="append", dest="posts", help="only this post")
    refresh.add_argument("--dry-run", action="store_true", help="show what would change only")
    commands.add_parser("sync", help="record merged and closed pull requests")
    commands.add_parser("status", help="list publications")
    abandon = commands.add_parser("abandon", help="give up a publication that never opened")
    abandon.add_argument("publication_id", type=int)
    args = parser.parse_args(argv)
    try:
        settings = PublishSettings()
    except ValidationError as error:
        print(f"configuration error: {error}", file=sys.stderr)
        return 2
    try:
        if args.command == "files":
            return _files(settings, args, now=now, rasterizer=rasterizer)
        if args.command == "check":
            return _check(settings, args, http_client)
        if args.command == "publish":
            return _publish(settings, args, now=now, rasterizer=rasterizer, http_client=http_client)
        if args.command == "refresh":
            return _refresh(settings, args, rasterizer=rasterizer, http_client=http_client)
        if args.command == "sync":
            return _sync(settings, http_client)
        if args.command == "status":
            return _status(settings)
        return _abandon(settings, args)
    except ConfigurationError as error:
        print(f"configuration error: {error}", file=sys.stderr)
        return 2
    except (PublishError, ReviewError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
