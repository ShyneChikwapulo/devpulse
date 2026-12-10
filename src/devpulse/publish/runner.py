from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session, sessionmaker

from devpulse.db.models import PublicationStatus
from devpulse.publish.bundle import build_bundle
from devpulse.publish.errors import PublishRejected
from devpulse.publish.github import PortfolioRepository
from devpulse.publish.model import PlannedCommit, PullRequest
from devpulse.publish.settings import HARD_MAX_PER_DAY
from devpulse.publish.store import (
    count_created_between,
    create_publication,
    finish_publication,
    list_publications,
    load_publication,
    mark_open,
)
from devpulse.publish.text import commit_message
from devpulse.render.png import Rasterizer

Sessions = sessionmaker[Session]


@dataclass(frozen=True)
class PublishReport:
    lines: tuple[str, ...]
    pull_request: PullRequest | None


@dataclass(frozen=True)
class SyncResult:
    publication_id: int
    pull_number: int
    state: str
    posts: tuple[tuple[int, str], ...]


def complete_publication(
    sessions: Sessions,
    repository: PortfolioRepository,
    rasterizer: Rasterizer,
    publication_id: int,
    zone: ZoneInfo,
) -> PullRequest:
    """Open the pull request of a saved publication. Safe to run again after any failure.

    The files are rebuilt from the snapshots stored with the publication, so a post revised
    meanwhile cannot change what was approved. A pull request that already exists for the
    branch is found first, so a retry never renders or writes twice.
    """
    with sessions() as session:
        record = load_publication(session, publication_id)
    if record is None:
        raise PublishRejected(f"publication {publication_id} does not exist")
    if record.status == PublicationStatus.OPEN.value and record.pr_number is not None:
        return repository.get_pull_request(record.pr_number)
    if record.status != PublicationStatus.OPENING.value:
        raise PublishRejected(f"publication {publication_id} is {record.status}, not opening")
    pull = repository.find_pull_request(record.branch)
    if pull is None:
        opened = record.opened_at.astimezone(zone)
        commits = [
            PlannedCommit(
                commit_message(post.event),
                build_bundle(post.event, post.result, opened, rasterizer).files,
            )
            for post in record.posts
        ]
        pull = repository.open_pull_request(
            branch=record.branch,
            base=record.base_branch,
            commits=commits,
            title=record.title,
            body=record.body,
        )
    with sessions.begin() as session:
        mark_open(session, publication_id, pull)
    return pull


def run_publish(
    sessions: Sessions,
    repository: PortfolioRepository,
    rasterizer: Rasterizer,
    *,
    owner_id: str,
    base_branch: str,
    zone: ZoneInfo,
    now: datetime,
    max_posts: int,
    max_per_day: int,
    force: bool,
) -> PublishReport:
    """Finish an interrupted publication, or open a new one if the daily limit allows it."""
    lines: list[str] = []
    with sessions() as session:
        interrupted = list_publications(session, owner_id, [PublicationStatus.OPENING.value])
    if interrupted:
        pull: PullRequest | None = None
        for record in interrupted:
            pull = complete_publication(sessions, repository, rasterizer, record.id, zone)
            lines.append(
                f"finished publication {record.id}: pull request #{pull.number} {pull.url}"
            )
        return PublishReport(tuple(lines), pull)
    cap = HARD_MAX_PER_DAY if force else min(max_per_day, HARD_MAX_PER_DAY)
    start = now.astimezone(zone).replace(hour=0, minute=0, second=0, microsecond=0)
    with sessions() as session:
        today = count_created_between(session, owner_id, start, start + timedelta(days=1))
    if today >= cap:
        hint = "" if force else " Run again tomorrow, or use --force for one more."
        lines.append(
            f"{today} publication(s) were already opened today and the limit is {cap}.{hint}"
        )
        return PublishReport(tuple(lines), None)
    with sessions.begin() as session:
        created = create_publication(
            session,
            owner_id,
            repository=repository.repository,
            base_branch=base_branch,
            opened_at=now,
            zone=zone,
            max_posts=max_posts,
        )
    lines += [f"post {item.post_id} left out: {item.reason}" for item in created.excluded]
    if created.publication_id is None:
        lines.append("no approved posts to publish")
        return PublishReport(tuple(lines), None)
    pull = complete_publication(sessions, repository, rasterizer, created.publication_id, zone)
    lines.append(f"opened pull request #{pull.number} with {created.count} post(s): {pull.url}")
    lines.append(
        "Look at the deploy preview, then merge it on GitHub to publish. "
        "Afterwards run: python -m devpulse.publish sync"
    )
    return PublishReport(tuple(lines), pull)


def sync_publications(
    sessions: Sessions, repository: PortfolioRepository, owner_id: str
) -> list[SyncResult]:
    """Look at every open pull request and record the ones that were merged or closed."""
    with sessions() as session:
        records = list_publications(session, owner_id, [PublicationStatus.OPEN.value])
    results: list[SyncResult] = []
    for record in records:
        if record.pr_number is None:
            continue
        pull = repository.get_pull_request(record.pr_number)
        if pull.merged:
            state, merged = "merged", True
        elif pull.state == "closed":
            state, merged = "closed", False
        else:
            results.append(SyncResult(record.id, pull.number, "open", ()))
            continue
        with sessions.begin() as session:
            changed = finish_publication(session, record.id, merged=merged)
        results.append(SyncResult(record.id, pull.number, state, tuple(sorted(changed.items()))))
    return results
