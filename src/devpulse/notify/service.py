from typing import Protocol

from sqlalchemy.orm import Session, sessionmaker

from devpulse.db.models import PostStatus
from devpulse.review.service import PostSummary, list_posts

Sessions = sessionmaker[Session]


class IssueSink(Protocol):
    def has_issue(self, title: str) -> bool: ...

    def open_issue(self, title: str, body: str) -> None: ...


def issue_title(post_id: int) -> str:
    return f"DevPulse: post {post_id} needs review"


def issue_body(post: PostSummary, mention: str | None) -> str:
    """Only what is already public: the repository of this issue is public too."""
    title = " ".join(post.title.split())
    lines = [f"@{mention}", ""] if mention else []
    lines += [
        f"Post {post.id}, {title}, needs a human look before it can be published.",
        "",
        "Use the review commands to read it, then approve, edit or skip it. "
        "Close this issue when you are done.",
    ]
    return "\n".join(lines)


def notify_reviews(
    sessions: Sessions, sink: IssueSink, owner_id: str, *, mention: str | None = None
) -> tuple[str, ...]:
    """Make sure every post that needs review has an issue, and open the ones that lack it."""
    with sessions() as session:
        posts = list_posts(session, owner_id, status=PostStatus.NEEDS_REVIEW.value)
    opened = 0
    for post in posts:
        title = issue_title(post.id)
        if sink.has_issue(title):
            continue
        sink.open_issue(title, issue_body(post, mention))
        opened += 1
    return (f"opened {opened} review issue(s)",) if opened else ()
