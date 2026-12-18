import argparse
import sys
from collections.abc import Sequence
from datetime import UTC, datetime

from pydantic import ValidationError

from devpulse.db.engine import create_db_engine, session_factory
from devpulse.publish.settings import PublishSettings
from devpulse.stats.service import collect_stats, format_stats


def main(argv: Sequence[str] | None = None, *, now: datetime | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="devpulse.stats", description="Count what DevPulse has done. Only reads."
    )
    parser.parse_args(argv)
    try:
        settings = PublishSettings()
    except ValidationError as error:
        print(f"configuration error: {error}", file=sys.stderr)
        return 2
    if settings.database_url is None:
        print(
            "configuration error: set DEVPULSE_DATABASE_URL to the database DevPulse uses",
            file=sys.stderr,
        )
        return 2
    sessions = session_factory(create_db_engine(settings.database_url.get_secret_value()))
    with sessions() as session:
        stats = collect_stats(session, settings.owner_id)
    for line in format_stats(stats, now or datetime.now(UTC)):
        print(line)
    return 0
