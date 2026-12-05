import argparse
import logging
import os
import signal
import socket
import sys
import threading
from collections.abc import Sequence
from types import FrameType

from pydantic import ValidationError

from devpulse.db.engine import create_db_engine, session_factory
from devpulse.db.models import JobStatus
from devpulse.ingestion.github.contents import GitHubContentsReader
from devpulse.ingestion.leethub.builder import RepositoryReader
from devpulse.jobs.handlers import DeliveryProcessor, ReaderFactory
from devpulse.jobs.kinds import PROCESS_DELIVERY
from devpulse.jobs.settings import WorkerSettings
from devpulse.jobs.worker import Worker


def github_reader_factory(token: str | None) -> ReaderFactory:
    def reader_for(repository: str) -> RepositoryReader:
        return GitHubContentsReader(repository, token=token)

    return reader_for


def build_worker(settings: WorkerSettings, *, reader_for: ReaderFactory | None = None) -> Worker:
    engine = create_db_engine(settings.database_url.get_secret_value())
    sessions = session_factory(engine)
    token = settings.github_token.get_secret_value() if settings.github_token else None
    processor = DeliveryProcessor(
        sessions,
        reader_for or github_reader_factory(token),
        allowed_repository=settings.github_repository,
    )
    return Worker(
        sessions,
        {PROCESS_DELIVERY: processor},
        worker_id=f"{socket.gethostname()}-{os.getpid()}",
    )


def main(argv: Sequence[str] | None = None, *, reader_for: ReaderFactory | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the DevPulse worker.")
    parser.add_argument("--once", action="store_true", help="process every due job, then exit")
    parser.add_argument("--poll-seconds", type=float, default=2.0)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    try:
        settings = WorkerSettings()
    except ValidationError as error:
        print(f"configuration error: {error}", file=sys.stderr)
        return 2
    worker = build_worker(settings, reader_for=reader_for)
    if args.once:
        results = worker.run_until_idle()
        for result in results:
            status = result.status.value if result.status else "lost"
            print(f"job {result.job_id} ({result.kind}): {status}")
        print(f"{len(results)} job(s) processed")
        return 1 if any(result.status is JobStatus.DEAD for result in results) else 0
    stop = threading.Event()

    def request_stop(signal_number: int, frame: FrameType | None) -> None:
        stop.set()

    signal.signal(signal.SIGINT, request_stop)
    signal.signal(signal.SIGTERM, request_stop)
    worker.run_forever(stop, args.poll_seconds)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
