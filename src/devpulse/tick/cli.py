import argparse
import logging
import signal
import sys
import threading
from collections.abc import Callable, Sequence
from datetime import datetime, time, timedelta
from types import FrameType

import httpx
from pydantic import ValidationError
from sqlalchemy.engine import make_url

from devpulse.analysis.factory import build_analysis_provider
from devpulse.analysis.providers import LLMProvider
from devpulse.db.engine import create_db_engine, session_factory
from devpulse.jobs.handlers import ReaderFactory
from devpulse.jobs.run import build_worker
from devpulse.jobs.settings import WorkerSettings
from devpulse.linkedin.config import LinkedInConfigError, build_linkedin
from devpulse.linkedin.service import run_linkedin, token_check
from devpulse.notify.issues import IssueNotifier
from devpulse.notify.service import notify_reviews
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
    linkedin_http_client: httpx.Client | None = None,
    notify_http_client: httpx.Client | None = None,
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
    linkedin_token = (
        publish_settings.linkedin_access_token.get_secret_value()
        if publish_settings.linkedin_access_token
        else ""
    )
    redactor = Redactor(
        enabled=publish_settings.hide_links,
        hidden=[
            publish_settings.portfolio_repository or "",
            linkedin_token,
            worker_settings.cloudflare_account_id or "",
            *database_names(worker_settings),
        ],
    )
    install_log_redaction(redactor)
    try:
        key = (
            worker_settings.gemini_api_key.get_secret_value()
            if worker_settings.gemini_api_key
            else None
        )
        cloudflare_token = (
            worker_settings.cloudflare_api_token.get_secret_value()
            if worker_settings.cloudflare_api_token
            else None
        )
        chosen = provider or build_analysis_provider(
            worker_settings.analysis_provider,
            worker_settings.fallback_provider,
            gemini_api_key=key,
            gemini_model=worker_settings.gemini_model,
            cloudflare_account_id=worker_settings.cloudflare_account_id,
            cloudflare_api_token=cloudflare_token,
            cloudflare_model=worker_settings.cloudflare_model,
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
    try:
        linkedin_client = build_linkedin(publish_settings, client=linkedin_http_client)
    except LinkedInConfigError as error:
        print(f"configuration error: {error}", file=sys.stderr)
        return 2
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

    linkedin: Callable[[datetime], tuple[str, ...]] | None = None
    if linkedin_client is not None and publish_settings.linkedin_from is not None:
        sending = linkedin_client
        since = datetime.combine(publish_settings.linkedin_from, time.min, tzinfo=zone)

        def post_to_linkedin(moment: datetime) -> tuple[str, ...]:
            warning, usable = token_check(
                publish_settings.linkedin_token_expires, moment.astimezone(zone).date()
            )
            lines = [warning] if warning else []
            if usable:
                lines += run_linkedin(
                    sessions,
                    sending,
                    used_rasterizer,
                    owner_id=config.owner_id,
                    link_url=publish_settings.linkedin_link_url,
                    since=since,
                    now=moment,
                )
            return tuple(lines)

        linkedin = post_to_linkedin

    notify: Callable[[datetime], tuple[str, ...]] | None = None
    notify_token = worker_settings.github_token
    if publish_settings.notify_repository and notify_token is not None:
        notify_repository = publish_settings.notify_repository
        notifier = IssueNotifier(
            notify_repository, notify_token.get_secret_value(), client=notify_http_client
        )

        def tell_about_reviews(moment: datetime) -> tuple[str, ...]:
            return notify_reviews(
                sessions, notifier, config.owner_id, mention=notify_repository.split("/")[0]
            )

        notify = tell_about_reviews
    elif publish_settings.notify_repository:
        logger.warning(
            "DEVPULSE_NOTIFY_REPOSITORY is set but there is no GitHub token, "
            "so no review issues are opened"
        )

    def tick() -> tuple[str, ...]:
        return run_tick(
            worker,
            sessions,
            config,
            repository=repository,
            rasterizer=used_rasterizer,
            poll=poll,
            linkedin=linkedin,
            notify=notify,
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
