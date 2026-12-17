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
from sqlalchemy.orm import Session, sessionmaker

from devpulse.analysis.factory import build_analysis_provider
from devpulse.analysis.providers import LLMProvider
from devpulse.db.engine import create_db_engine, session_factory
from devpulse.db.models import JobStatus
from devpulse.ingestion.github.contents import GitHubContentsReader
from devpulse.ingestion.leethub.builder import RepositoryReader
from devpulse.jobs.analyse import AnalysisProcessor
from devpulse.jobs.handlers import DeliveryProcessor, ReaderFactory
from devpulse.jobs.kinds import ANALYSE_POST, PROCESS_DELIVERY
from devpulse.jobs.settings import WorkerSettings
from devpulse.jobs.worker import Handler, Worker
from devpulse.posts.analysis_store import queue_pending_analyses


def github_reader_factory(token: str | None) -> ReaderFactory:
    def reader_for(repository: str) -> RepositoryReader:
        return GitHubContentsReader(repository, token=token)

    return reader_for


def build_worker(
    settings: WorkerSettings,
    sessions: sessionmaker[Session],
    *,
    reader_for: ReaderFactory | None = None,
    provider: LLMProvider | None = None,
) -> Worker:
    token = settings.github_token.get_secret_value() if settings.github_token else None
    processor = DeliveryProcessor(
        sessions,
        reader_for or github_reader_factory(token),
        allowed_repository=settings.github_repository,
        queue_analysis=provider is not None,
    )
    handlers: dict[str, Handler] = {PROCESS_DELIVERY: processor}
    if provider is not None:
        handlers[ANALYSE_POST] = AnalysisProcessor(
            sessions, provider, second_opinion=settings.analysis_second_opinion
        )
    return Worker(sessions, handlers, worker_id=f"{socket.gethostname()}-{os.getpid()}")


def main(
    argv: Sequence[str] | None = None,
    *,
    reader_for: ReaderFactory | None = None,
    provider: LLMProvider | None = None,
) -> int:
    parser = argparse.ArgumentParser(description="Run the DevPulse worker.")
    parser.add_argument("--once", action="store_true", help="process every due job, then exit")
    parser.add_argument("--poll-seconds", type=float, default=2.0)
    parser.add_argument(
        "--queue-analysis",
        action="store_true",
        help="queue analysis for posts that are still received, then carry on",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    try:
        settings = WorkerSettings()
    except ValidationError as error:
        print(f"configuration error: {error}", file=sys.stderr)
        return 2
    try:
        key = settings.gemini_api_key.get_secret_value() if settings.gemini_api_key else None
        cloudflare_token = (
            settings.cloudflare_api_token.get_secret_value()
            if settings.cloudflare_api_token
            else None
        )
        chosen = provider or build_analysis_provider(
            settings.analysis_provider,
            settings.fallback_provider,
            gemini_api_key=key,
            gemini_model=settings.gemini_model,
            cloudflare_account_id=settings.cloudflare_account_id,
            cloudflare_api_token=cloudflare_token,
            cloudflare_model=settings.cloudflare_model,
        )
    except ValueError as error:
        print(f"configuration error: {error}", file=sys.stderr)
        return 2
    if args.queue_analysis and chosen is None:
        print(
            "configuration error: set DEVPULSE_ANALYSIS_PROVIDER to a provider "
            "before queueing analysis",
            file=sys.stderr,
        )
        return 2
    engine = create_db_engine(settings.database_url.get_secret_value())
    sessions = session_factory(engine)
    if args.queue_analysis:
        with sessions.begin() as session:
            queued = queue_pending_analyses(session, settings.owner_id)
        print(f"{queued} analysis job(s) queued")
    worker = build_worker(settings, sessions, reader_for=reader_for, provider=chosen)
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
