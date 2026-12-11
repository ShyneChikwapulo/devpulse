import argparse
import sys
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

import httpx
from pydantic import ValidationError

from devpulse.db.engine import create_db_engine, session_factory
from devpulse.ingestion.github.contents import GitHubError
from devpulse.jobs.settings import WorkerSettings
from devpulse.poll.cursor import get_cursor
from devpulse.poll.history import GitHubHistory
from devpulse.poll.runner import PollError, import_folder, poll_repository
from devpulse.service.sinks import DatabaseSink


def main(
    argv: Sequence[str] | None = None,
    *,
    http_client: httpx.Client | None = None,
    now: datetime | None = None,
) -> int:
    parser = argparse.ArgumentParser(
        prog="devpulse.poll", description="Follow the solutions repository."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("once", help="read the new commits once")
    importer = commands.add_parser("import", help="add one existing folder, such as 0001-two-sum")
    importer.add_argument("folder")
    commands.add_parser("status", help="show where reading stopped")
    args = parser.parse_args(argv)
    try:
        settings = WorkerSettings()
    except ValidationError as error:
        print(f"configuration error: {error}", file=sys.stderr)
        return 2
    repository = settings.github_repository
    if repository is None:
        print(
            "configuration error: set DEVPULSE_GITHUB_REPOSITORY to the solutions repository",
            file=sys.stderr,
        )
        return 2
    sessions = session_factory(create_db_engine(settings.database_url.get_secret_value()))
    token = settings.github_token.get_secret_value() if settings.github_token else None
    history = GitHubHistory(repository, token=token, client=http_client)
    sink = DatabaseSink(sessions, settings.owner_id)
    moment = now or datetime.now(UTC)
    try:
        if args.command == "status":
            with sessions() as session:
                cursor = get_cursor(session, settings.owner_id, repository)
            if cursor is None:
                print(f"not following {repository} yet; run: python -m devpulse.poll once")
            else:
                print(
                    f"following {repository} ({cursor.branch}) at {cursor.last_sha[:10]}, "
                    f"updated {cursor.updated_at:%Y-%m-%d %H:%M} UTC"
                )
        elif args.command == "import":
            result = import_folder(
                history, sink, repository=repository, folder=args.folder, now=moment
            )
            print("\n".join(result.lines))
        else:
            result = poll_repository(
                sessions,
                history,
                sink,
                owner_id=settings.owner_id,
                repository=repository,
                now=moment,
                settle=timedelta(seconds=settings.poll_settle_seconds),
                max_commits=settings.poll_max_commits,
            )
            print("\n".join(result.lines) or "nothing new")
    except (GitHubError, PollError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0
