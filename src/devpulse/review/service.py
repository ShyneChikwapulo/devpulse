from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from devpulse.analysis.schema import AnalysisResult
from devpulse.analysis.validation import review_analysis
from devpulse.core.events import SolutionEvent
from devpulse.db.models import Analysis, Post, PostStatus

HUMAN_PROVIDER = "human"
HUMAN_MODEL = "manual"
HUMAN_PROMPT = "manual"

_APPROVABLE = {PostStatus.READY.value, PostStatus.NEEDS_REVIEW.value}
_EDITABLE = {PostStatus.NEEDS_REVIEW.value, PostStatus.READY.value, PostStatus.APPROVED.value}
_SKIPPABLE = {
    PostStatus.RECEIVED.value,
    PostStatus.NEEDS_REVIEW.value,
    PostStatus.READY.value,
    PostStatus.APPROVED.value,
    PostStatus.SCHEDULED.value,
    PostStatus.FAILED.value,
}


class ReviewError(Exception):
    """A request that cannot be carried out. The message says why and what to do instead."""


@dataclass(frozen=True)
class AnalysisRecord:
    id: int
    outcome: str
    provider: str
    model: str
    prompt_version: str
    reasons: tuple[str, ...]
    result: AnalysisResult | None
    created_at: datetime


@dataclass(frozen=True)
class PostSummary:
    id: int
    problem_key: str
    status: str
    revision: int
    title: str
    time_complexity: str | None
    space_complexity: str | None
    updated_at: datetime


@dataclass(frozen=True)
class PostDetail:
    id: int
    problem_key: str
    status: str
    revision: int
    event: SolutionEvent
    analysis: AnalysisRecord | None


def _latest_analysis(session: Session, post_id: int, revision: int) -> Analysis | None:
    """The newest analysis of the post's current revision, whoever wrote it."""
    return session.scalars(
        select(Analysis)
        .where(Analysis.post_id == post_id, Analysis.revision == revision)
        .order_by(Analysis.id.desc())
        .limit(1)
    ).first()


def _record(row: Analysis) -> AnalysisRecord:
    return AnalysisRecord(
        id=row.id,
        outcome=row.outcome,
        provider=row.provider,
        model=row.model,
        prompt_version=row.prompt_version,
        reasons=tuple(row.reasons),
        result=AnalysisResult.model_validate(row.result) if row.result else None,
        created_at=row.created_at,
    )


def _locked_post(session: Session, owner_id: str, post_id: int) -> Post:
    post = session.scalars(
        select(Post).where(Post.id == post_id, Post.owner_id == owner_id).with_for_update()
    ).one_or_none()
    if post is None:
        raise ReviewError(f"post {post_id} does not exist")
    return post


def _set_status(session: Session, post_id: int, status: PostStatus) -> None:
    session.execute(
        update(Post)
        .where(Post.id == post_id)
        .values(status=status.value, updated_at=func.now())
        .execution_options(synchronize_session=False)
    )


def list_posts(session: Session, owner_id: str, *, status: str | None = None) -> list[PostSummary]:
    known = [state.value for state in PostStatus]
    if status is not None and status not in known:
        raise ReviewError(f"unknown status {status!r}; use one of: {', '.join(known)}")
    query = select(Post).where(Post.owner_id == owner_id).order_by(Post.id)
    if status is not None:
        query = query.where(Post.status == status)
    summaries: list[PostSummary] = []
    for post in list(session.scalars(query)):
        row = _latest_analysis(session, post.id, post.revision)
        result = _record(row).result if row else None
        summaries.append(
            PostSummary(
                id=post.id,
                problem_key=post.problem_key,
                status=post.status,
                revision=post.revision,
                title=SolutionEvent.model_validate(post.event).problem.title,
                time_complexity=result.time_complexity.big_o if result else None,
                space_complexity=result.space_complexity.big_o if result else None,
                updated_at=post.updated_at,
            )
        )
    return summaries


def get_post(session: Session, owner_id: str, post_id: int) -> PostDetail:
    post = session.scalars(
        select(Post).where(Post.id == post_id, Post.owner_id == owner_id)
    ).one_or_none()
    if post is None:
        raise ReviewError(f"post {post_id} does not exist")
    row = _latest_analysis(session, post.id, post.revision)
    return PostDetail(
        id=post.id,
        problem_key=post.problem_key,
        status=post.status,
        revision=post.revision,
        event=SolutionEvent.model_validate(post.event),
        analysis=_record(row) if row else None,
    )


def approve(session: Session, owner_id: str, post_id: int, *, accept_reasons: bool = False) -> None:
    """Approve a post for publishing.

    A post that needs review is only approved after its reasons were accepted on purpose, and a
    post without an analysis result cannot be approved because there is nothing to publish.
    """
    post = _locked_post(session, owner_id, post_id)
    if post.status not in _APPROVABLE:
        raise ReviewError(
            f"post {post_id} is {post.status}; only ready or needs_review posts can be approved"
        )
    row = _latest_analysis(session, post.id, post.revision)
    if row is None or row.result is None:
        raise ReviewError(
            f"post {post_id} has no analysis to publish; give one with edit --from-file"
        )
    if post.status == PostStatus.NEEDS_REVIEW.value and not accept_reasons:
        reasons = "; ".join(row.reasons) or "no reason was recorded"
        raise ReviewError(
            f"post {post_id} needs review: {reasons}. Read them, then approve with --accept-reasons"
        )
    _set_status(session, post.id, PostStatus.APPROVED)


def skip(session: Session, owner_id: str, post_id: int) -> None:
    post = _locked_post(session, owner_id, post_id)
    if post.status not in _SKIPPABLE:
        raise ReviewError(f"post {post_id} is {post.status} and cannot be skipped")
    _set_status(session, post.id, PostStatus.SKIPPED)


def reopen(session: Session, owner_id: str, post_id: int) -> PostStatus:
    """Bring a skipped post back, to review if it has an analysis and to received if not."""
    post = _locked_post(session, owner_id, post_id)
    if post.status != PostStatus.SKIPPED.value:
        raise ReviewError(f"post {post_id} is {post.status}, not skipped")
    row = _latest_analysis(session, post.id, post.revision)
    has_result = row is not None and row.result is not None
    target = PostStatus.NEEDS_REVIEW if has_result else PostStatus.RECEIVED
    _set_status(session, post.id, target)
    return target


def edit(session: Session, owner_id: str, post_id: int, result: AnalysisResult) -> list[str]:
    """Store a human version of the analysis as a new row and make the post ready again.

    The rules are checked for information only: they return warnings and never block, because
    a person may want something the rules do not allow, such as a caption without a question. The
    earlier analyses are kept as history, and the publisher uses the newest one.
    """
    post = _locked_post(session, owner_id, post_id)
    if post.status not in _EDITABLE:
        raise ReviewError(
            f"post {post_id} is {post.status}; only posts that need review, are ready or "
            "are approved can be edited"
        )
    code = SolutionEvent.model_validate(post.event).submission.code
    reviewed = review_analysis(result, code)
    session.add(
        Analysis(
            owner_id=owner_id,
            post_id=post.id,
            revision=post.revision,
            outcome="ready",
            result=reviewed.result.model_dump(mode="json"),
            reasons=[],
            provider=HUMAN_PROVIDER,
            model=HUMAN_MODEL,
            prompt_version=HUMAN_PROMPT,
            usage=None,
        )
    )
    _set_status(session, post.id, PostStatus.READY)
    return list(reviewed.reasons)
