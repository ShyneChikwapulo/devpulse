import argparse
import logging
import signal
import sys
import threading
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from types import FrameType

import httpx
from pydantic import ValidationError
from sqlalchemy.engine import make_url

from devpulse.analysis.factory import build_provider
from devpulse.analysis.providers import LLMProvider
from devpulse.db.engine import create_db_engine, session_factory
from devpulse.jobs.handlers import ReaderFactory
from devpulse.jobs.run import build_worker
from devpulse.jobs.settings import WorkerSettings
from devpulse.poll.history import GitHubHistory
from devpulse.poll.runner import poll_repository
from devpulse.publish.auth import AuthConfigError, build_token_source
from devpulse.publish.github import PortfolioRepository
from devpulse.publish.settings import PublishSettings
from devpulse.render.png import Rasterizer, get_rasterizer
from devpulse.service.sinks import DatabaseSink
from devpulse.tick.redact import Redactor, install_log_redaction
from devpulse.tick.runner import TickConfig, run_forever, run_tick

logger = logging.getLogger("devpulse.tick")


def database_names(settings: WorkerSettings) -> list[str]:
    """The names of the database that a public log must not show: its host and its password."""
    url = make_url(settings.database_url.get_secret_value())
    return [name for name in (url.host, url.password) if name]


def main(
    argv: Sequence[str] | None = None,
    *,
    provider: LLMProvider | None = None,
    reader_for: ReaderFactory | None = None,
    rasterizer: Rasterizer | None = None,
    http_client: httpx.Client | None = None,
    history_client: httpx.Client | None = None,
    now: datetime | None = None,
) -> int:
    parser = argparse.ArgumentParser(prog="devpulse.tick", description="Run DevPulse hands-off.")
    parser.add_argument("--once", action="store_true", help="do one pass and exit")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        worker_settings = WorkerSettings()
        publish_settings = PublishSettings()
    except ValidationError as error:
        print(f"configuration error: {error}", file=sys.stderr)
        return 2
    redactor = Redactor(
        enabled=publish_settings.hide_links,
        hidden=[publish_settings.portfolio_repository or "", *database_names(worker_settings)],
    )
    install_log_redaction(redactor)
    try:
        key = (
            worker_settings.gemini_api_key.get_secret_value()
            if worker_settings.gemini_api_key
            else None
        )
        chosen = provider or build_provider(
            worker_settings.analysis_provider,
            gemini_api_key=key,
            gemini_model=worker_settings.gemini_model,
        )
        used_rasterizer = rasterizer or get_rasterizer(publish_settings.rasterizer)
    except ValueError as error:
        print(f"configuration error: {error}", file=sys.stderr)
        return 2
    sessions = session_factory(create_db_engine(worker_settings.database_url.get_secret_value()))
    repository: PortfolioRepository | None = None
    try:
        portfolio_source = build_token_source(publish_settings, http_client=http_client)
    except AuthConfigError as error:
        print(f"configuration error: {error}", file=sys.stderr)
        return 2
    if publish_settings.portfolio_repository and portfolio_source is not None:
        repository = PortfolioRepository(
            publish_settings.portfolio_repository, portfolio_source, client=http_client
        )
    else:
        logger.warning("no portfolio repository or credentials are set, so nothing is published")
    zone = publish_settings.zone()
    config = TickConfig(
        owner_id=publish_settings.owner_id,
        zone=zone,
        publish_at=publish_settings.publish_at,
        auto_approve=publish_settings.auto_approve,
        queue_analysis=chosen is not None,
        analysis_retry=timedelta(minutes=publish_settings.analysis_retry_minutes),
        base_branch=publish_settings.portfolio_base_branch,
        max_posts=publish_settings.publish_max_posts,
        max_per_day=publish_settings.publish_max_per_day,
    )
    worker = build_worker(worker_settings, sessions, reader_for=reader_for, provider=chosen)
    poll: Callable[[datetime], tuple[str, ...]] | None = None
    if worker_settings.github_repository:
        solutions = worker_settings.github_repository
        solutions_token = (
            worker_settings.github_token.get_secret_value()
            if worker_settings.github_token
            else None
        )
        history = GitHubHistory(solutions, token=solutions_token, client=history_client)
        sink = DatabaseSink(sessions, config.owner_id)
        settle = timedelta(seconds=worker_settings.poll_settle_seconds)

        def read_new_commits(moment: datetime) -> tuple[str, ...]:
            return poll_repository(
                sessions,
                history,
                sink,
                owner_id=config.owner_id,
                repository=solutions,
                now=moment,
                settle=settle,
                max_commits=worker_settings.poll_max_commits,
            ).lines

        poll = read_new_commits

    def tick() -> tuple[str, ...]:
        return run_tick(
            worker,
            sessions,
            config,
            repository=repository,
            rasterizer=used_rasterizer,
            poll=poll,
            now=now or datetime.now(zone),
        )

    if args.once:
        lines = tick()
        for line in lines:
            print(redactor(line))
        if not lines:
            print("nothing to do")
        return 0
    stop = threading.Event()

    def request_stop(signal_number: int, frame: FrameType | None) -> None:
        stop.set()

    signal.signal(signal.SIGINT, request_stop)
    signal.signal(signal.SIGTERM, request_stop)
    logger.info(
        "running every %s seconds; publishing from %s %s; auto-approve %s",
        publish_settings.tick_seconds,
        publish_settings.publish_at.strftime("%H:%M"),
        publish_settings.timezone,
        "on" if publish_settings.auto_approve else "off",
    )
    run_forever(tick, stop, publish_settings.tick_seconds)
    return 0
