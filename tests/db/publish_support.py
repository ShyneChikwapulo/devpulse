from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session, sessionmaker

from devpulse.posts.analysis_store import begin_analysis, finish_analysis
from devpulse.posts.store import record_solution
from devpulse.review import service
from tests.analysis.golden import two_sum_code
from tests.db.analysis_support import make_outcome
from tests.db.events import make_event

Sessions = sessionmaker[Session]
SAST = timezone(timedelta(hours=2))
OWNER = "local"
NOW = datetime(2026, 12, 9, 11, 8, 20, tzinfo=SAST)


def long_code(lines: int) -> str:
    return "\n".join(f"int value{index} = {index};" for index in range(lines))


def approved_post(
    sessions: Sessions,
    *,
    number: int = 1,
    slug: str = "two-sum",
    code: str | None = None,
    owner_id: str = OWNER,
) -> int:
    """A post that was analysed and approved, the way it is when it waits to be published."""
    event = make_event(code=code if code is not None else two_sum_code(), number=number, slug=slug)
    with sessions.begin() as session:
        post_id = record_solution(session, owner_id=owner_id, event=event).post_id
        assert begin_analysis(session, post_id, 1) is not None
        assert finish_analysis(
            session, owner_id=owner_id, post_id=post_id, revision=1, outcome=make_outcome()
        )
        service.approve(session, owner_id, post_id)
    return post_id
