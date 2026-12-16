import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session, sessionmaker

from devpulse.db.models import JobStatus, PublicationStatus
from devpulse.jobs.worker import Worker
from devpulse.posts.analysis_store import queue_pending_analyses
from devpulse.publish.auto import auto_approve
from devpulse.publish.errors import PublishError
from devpulse.publish.github import PortfolioRepository
from devpulse.publish.runner import run_publish, sync_publications
from devpulse.publish.store import list_publications
from devpulse.render.png import Rasterizer

logger = logging.getLogger("devpulse.tick")
Sessions = sessionmaker[Session]


@dataclass(frozen=True)
class TickConfig:
    owner_id: str
    zone: ZoneInfo
    publish_at: time
    auto_approve: bool
    queue_analysis: bool
    analysis_retry: timedelta
    base_branch: str
    max_posts: int
    max_per_day: int


def publish_due(now: datetime, zone: ZoneInfo, publish_at: time) -> bool:
    """True from the publish time until the end of the day, in the owner's timezone."""
    return now.astimezone(zone).time() >= publish_at


def run_tick(
    worker: Worker,
    sessions: Sessions,
    config: TickConfig,
    *,
    repository: PortfolioRepository | None,
    rasterizer: Rasterizer,
    now: datetime,
    poll: Callable[[datetime], tuple[str, ...]] | None = None,
    linkedin: Callable[[datetime], tuple[str, ...]] | None = None,
    notify: Callable[[datetime], tuple[str, ...]] | None = None,
) -> tuple[str, ...]:
    """Do everything that is due, once. It keeps no state, so any scheduler can call it.

    Each stage runs on its own: when one fails it is reported and the others still run, and the
    next tick tries again. Without a repository nothing is published or synced.
    """
    lines: list[str] = []

    def stage(name: str, action: Callable[[], None]) -> None:
        try:
            action()
        except PublishError as error:
            logger.warning("%s: %s", name, error)
            lines.append(f"{name} failed: {type(error).__name__}: {error}")
        except Exception as error:
            if getattr(error, "transient", False):
                logger.warning("%s: %s", name, error)
            else:
                logger.exception("%s failed", name)
            lines.append(f"{name} failed: {type(error).__name__}: {error}")

    def queue() -> None:
        with sessions.begin() as session:
            queued = queue_pending_analyses(
                session, config.owner_id, cooldown=config.analysis_retry
            )
        if queued:
            lines.append(f"queued analysis for {queued} post(s)")

    def jobs() -> None:
        results = worker.run_until_idle()
        if results:
            lines.append(f"{len(results)} job(s) processed")
        lines.extend(
            f"job {result.job_id} ({result.kind}) died"
            for result in results
            if result.status is JobStatus.DEAD
        )

    def approve() -> None:
        with sessions.begin() as session:
            approved = auto_approve(session, config.owner_id)
        if approved:
            lines.append("approved post(s) " + ", ".join(str(post_id) for post_id in approved))

    def sync() -> None:
        if repository is None:
            return
        for result in sync_publications(sessions, repository, config.owner_id):
            if result.state == "open":
                continue
            moved = ", ".join(f"post {post_id} {status}" for post_id, status in result.posts)
            suffix = f": {moved}" if moved else ""
            lines.append(f"pull request #{result.pull_number} is {result.state}{suffix}")

    def publish() -> None:
        if repository is None:
            return
        with sessions() as session:
            unfinished = list_publications(
                session, config.owner_id, [PublicationStatus.OPENING.value]
            )
        if not unfinished and not publish_due(now, config.zone, config.publish_at):
            return
        report = run_publish(
            sessions,
            repository,
            rasterizer,
            owner_id=config.owner_id,
            base_branch=config.base_branch,
            zone=config.zone,
            now=now,
            max_posts=config.max_posts,
            max_per_day=config.max_per_day,
            force=False,
        )
        if report.pull_request is not None:
            lines.extend(report.lines)
            return
        for line in report.lines:
            logger.debug("publishing: %s", line)

    def poll_stage() -> None:
        if poll is not None:
            lines.extend(poll(now))

    def linkedin_stage() -> None:
        if linkedin is not None:
            lines.extend(linkedin(now))

    def notify_stage() -> None:
        if notify is not None:
            lines.extend(notify(now))

    stage("polling for new solutions", poll_stage)
    if config.queue_analysis:
        stage("queueing analysis", queue)
    stage("processing jobs", jobs)
    if config.auto_approve:
        stage("approving posts", approve)
    stage("notifying about posts to review", notify_stage)
    stage("syncing pull requests", sync)
    stage("publishing", publish)
    stage("posting to LinkedIn", linkedin_stage)
    return tuple(lines)


def run_forever(
    tick: Callable[[], tuple[str, ...]], stop: threading.Event, interval: float
) -> None:
    """Call tick again and again until stop is set. A tick that fails does not end the loop."""
    while not stop.is_set():
        try:
            for line in tick():
                logger.info(line)
        except Exception:
            logger.exception("tick failed")
        stop.wait(interval)
