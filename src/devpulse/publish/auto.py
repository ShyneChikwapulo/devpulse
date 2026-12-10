from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from devpulse.db.models import Analysis, Post, PostStatus, PublicationPost
from devpulse.review import service
from devpulse.review.service import ReviewError


def auto_approve(session: Session, owner_id: str) -> list[int]:
    """Approve every ready post whose analysis passed every rule and that was never proposed.

    The pull request is the real look at a post, so a clean post may go forward without a
    command. A post that needs review is never approved here. A post that was in a publication
    before, such as one whose pull request was closed, is left for a person to approve again,
    so that a post that was turned down does not come back every day. An analysis written by a
    person counts as decided. Returns the ids of the posts that were approved.
    """
    candidates = list(
        session.scalars(
            select(Post)
            .where(
                Post.owner_id == owner_id,
                Post.status == PostStatus.READY.value,
                ~exists().where(PublicationPost.post_id == Post.id),
            )
            .order_by(Post.id)
        )
    )
    approved: list[int] = []
    for post in candidates:
        analysis = session.scalars(
            select(Analysis)
            .where(Analysis.post_id == post.id, Analysis.revision == post.revision)
            .order_by(Analysis.id.desc())
            .limit(1)
        ).first()
        if analysis is None or analysis.result is None:
            continue
        if analysis.outcome != "ready" or analysis.reasons:
            continue
        try:
            service.approve(session, owner_id, post.id)
        except ReviewError:
            continue
        approved.append(post.id)
    return approved
