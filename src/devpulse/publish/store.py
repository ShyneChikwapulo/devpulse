import secrets
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from devpulse.analysis.schema import AnalysisResult
from devpulse.core.events import SolutionEvent
from devpulse.db.models import (
    Analysis,
    Post,
    PostStatus,
    Publication,
    PublicationPost,
    PublicationStatus,
)
from devpulse.publish.errors import PublishRejected
from devpulse.publish.model import PullRequest
from devpulse.publish.text import branch_name, pull_request_text
from devpulse.render.layout import CodeDoesNotFit
from devpulse.render.pages import plan_pages

_LIVE = (
    PublicationStatus.OPENING.value,
    PublicationStatus.OPEN.value,
    PublicationStatus.MERGED.value,
)


@dataclass(frozen=True)
class PostSnapshot:
    post_id: int
    revision: int
    analysis_id: int
    event: SolutionEvent
    result: AnalysisResult


@dataclass(frozen=True)
class PublicationRecord:
    id: int
    owner_id: str
    repository: str
    base_branch: str
    branch: str
    status: str
    title: str
    body: str
    pr_number: int | None
    pr_url: str | None
    opened_at: datetime
    posts: tuple[PostSnapshot, ...]


@dataclass(frozen=True)
class Excluded:
    post_id: int
    reason: str


@dataclass(frozen=True)
class Created:
    publication_id: int | None
    count: int
    excluded: tuple[Excluded, ...]


def _set_post_status(session: Session, post_id: int, status: PostStatus) -> None:
    session.execute(
        update(Post)
        .where(Post.id == post_id)
        .values(status=status.value, updated_at=func.now())
        .execution_options(synchronize_session=False)
    )


def _already_published(session: Session, post_id: int) -> bool:
    count = session.scalar(
        select(func.count())
        .select_from(PublicationPost)
        .join(Publication, Publication.id == PublicationPost.publication_id)
        .where(PublicationPost.post_id == post_id, Publication.status.in_(_LIVE))
    )
    return bool(count)


def create_publication(
    session: Session,
    owner_id: str,
    *,
    repository: str,
    base_branch: str,
    opened_at: datetime,
    zone: ZoneInfo,
    max_posts: int,
) -> Created:
    """Select approved posts, snapshot them in a new publication and mark them publishing.

    Posts that cannot be published are left out with a reason: one whose code cannot be shown
    on cards is marked failed, and one that was published before is left as it is, because
    updating a published post in place is not supported yet. Nothing is sent to GitHub here.
    """
    posts = list(
        session.scalars(
            select(Post)
            .where(Post.owner_id == owner_id, Post.status == PostStatus.APPROVED.value)
            .order_by(Post.id)
            .with_for_update()
        )
    )
    chosen: list[PostSnapshot] = []
    excluded: list[Excluded] = []
    for post in posts:
        if len(chosen) >= max_posts:
            break
        analysis = session.scalars(
            select(Analysis)
            .where(Analysis.post_id == post.id, Analysis.revision == post.revision)
            .order_by(Analysis.id.desc())
            .limit(1)
        ).first()
        if analysis is None or analysis.result is None:
            excluded.append(Excluded(post.id, "it has no analysis result to publish"))
            continue
        if _already_published(session, post.id):
            reason = "it was already published, and updating a published post is not supported yet"
            excluded.append(Excluded(post.id, reason))
            continue
        event = SolutionEvent.model_validate(post.event)
        try:
            plan_pages(event.submission.code.split("\n"))
        except CodeDoesNotFit as error:
            _set_post_status(session, post.id, PostStatus.FAILED)
            excluded.append(Excluded(post.id, f"its code cannot be shown on cards: {error}"))
            continue
        result = AnalysisResult.model_validate(analysis.result)
        chosen.append(PostSnapshot(post.id, post.revision, analysis.id, event, result))
    if not chosen:
        return Created(None, 0, tuple(excluded))
    day = opened_at.astimezone(zone).date()
    title, body = pull_request_text([(item.event, item.result) for item in chosen], day)
    publication = Publication(
        owner_id=owner_id,
        repository=repository,
        base_branch=base_branch,
        branch=f"pending-{secrets.token_hex(8)}",
        status=PublicationStatus.OPENING.value,
        title=title,
        body=body,
        opened_at=opened_at,
    )
    session.add(publication)
    session.flush()
    publication.branch = branch_name(day, publication.id)
    for item in chosen:
        session.add(
            PublicationPost(
                publication_id=publication.id,
                post_id=item.post_id,
                revision=item.revision,
                analysis_id=item.analysis_id,
                event=item.event.model_dump(mode="json"),
                result=item.result.model_dump(mode="json"),
            )
        )
        _set_post_status(session, item.post_id, PostStatus.PUBLISHING)
    return Created(publication.id, len(chosen), tuple(excluded))


def _record(session: Session, publication: Publication) -> PublicationRecord:
    rows = session.scalars(
        select(PublicationPost)
        .where(PublicationPost.publication_id == publication.id)
        .order_by(PublicationPost.post_id)
    )
    posts = tuple(
        PostSnapshot(
            post_id=row.post_id,
            revision=row.revision,
            analysis_id=row.analysis_id,
            event=SolutionEvent.model_validate(row.event),
            result=AnalysisResult.model_validate(row.result),
        )
        for row in rows
    )
    return PublicationRecord(
        id=publication.id,
        owner_id=publication.owner_id,
        repository=publication.repository,
        base_branch=publication.base_branch,
        branch=publication.branch,
        status=publication.status,
        title=publication.title,
        body=publication.body,
        pr_number=publication.pr_number,
        pr_url=publication.pr_url,
        opened_at=publication.opened_at,
        posts=posts,
    )


def load_publication(session: Session, publication_id: int) -> PublicationRecord | None:
    publication = session.get(Publication, publication_id)
    return None if publication is None else _record(session, publication)


def list_publications(
    session: Session, owner_id: str, statuses: Sequence[str] | None = None
) -> list[PublicationRecord]:
    query = select(Publication).where(Publication.owner_id == owner_id).order_by(Publication.id)
    if statuses is not None:
        query = query.where(Publication.status.in_(list(statuses)))
    return [_record(session, publication) for publication in list(session.scalars(query))]


def mark_open(session: Session, publication_id: int, pull_request: PullRequest) -> None:
    session.execute(
        update(Publication)
        .where(
            Publication.id == publication_id,
            Publication.status.in_([PublicationStatus.OPENING.value, PublicationStatus.OPEN.value]),
        )
        .values(
            status=PublicationStatus.OPEN.value,
            pr_number=pull_request.number,
            pr_url=pull_request.url,
            updated_at=func.now(),
        )
        .execution_options(synchronize_session=False)
    )


def _release(session: Session, publication_id: int, *, when_current: PostStatus) -> dict[int, str]:
    """Move the posts of a publication on. A post revised in the meantime goes to received."""
    changed: dict[int, str] = {}
    rows = session.scalars(
        select(PublicationPost)
        .where(PublicationPost.publication_id == publication_id)
        .order_by(PublicationPost.post_id)
    )
    for row in list(rows):
        post = session.scalars(
            select(Post).where(Post.id == row.post_id).with_for_update()
        ).one_or_none()
        if post is None or post.status != PostStatus.PUBLISHING.value:
            continue
        status = when_current if post.revision == row.revision else PostStatus.RECEIVED
        _set_post_status(session, post.id, status)
        changed[post.id] = status.value
    return changed


def _finish(session: Session, publication_id: int, status: PublicationStatus) -> None:
    session.execute(
        update(Publication)
        .where(Publication.id == publication_id)
        .values(status=status.value, finished_at=func.now(), updated_at=func.now())
        .execution_options(synchronize_session=False)
    )


def finish_publication(session: Session, publication_id: int, *, merged: bool) -> dict[int, str]:
    """Record that a pull request was merged, or closed without merging, and move its posts on.

    Merged posts become published. After a close without merging they become ready, so nothing
    is published again without a fresh approval. Returns the new status of each post that moved.
    """
    publication = session.scalars(
        select(Publication).where(Publication.id == publication_id).with_for_update()
    ).one_or_none()
    if publication is None or publication.status != PublicationStatus.OPEN.value:
        return {}
    when_current = PostStatus.PUBLISHED if merged else PostStatus.READY
    changed = _release(session, publication_id, when_current=when_current)
    _finish(
        session, publication_id, PublicationStatus.MERGED if merged else PublicationStatus.CLOSED
    )
    return changed


def abandon_publication(session: Session, owner_id: str, publication_id: int) -> dict[int, str]:
    """Give up a publication whose pull request was never opened and free its posts."""
    publication = session.scalars(
        select(Publication)
        .where(Publication.id == publication_id, Publication.owner_id == owner_id)
        .with_for_update()
    ).one_or_none()
    if publication is None:
        raise PublishRejected(f"publication {publication_id} does not exist")
    if publication.status != PublicationStatus.OPENING.value:
        raise PublishRejected(
            f"publication {publication_id} is {publication.status}; only one whose pull request "
            "was never opened can be abandoned. For an open one, close the pull request on "
            "GitHub and run sync"
        )
    changed = _release(session, publication_id, when_current=PostStatus.APPROVED)
    _finish(session, publication_id, PublicationStatus.FAILED)
    return changed


def count_created_between(session: Session, owner_id: str, start: datetime, end: datetime) -> int:
    """How many publications were opened in a time range. Abandoned ones do not count."""
    count = session.scalar(
        select(func.count())
        .select_from(Publication)
        .where(
            Publication.owner_id == owner_id,
            Publication.opened_at >= start,
            Publication.opened_at < end,
            Publication.status != PublicationStatus.FAILED.value,
        )
    )
    return int(count or 0)
