from sqlalchemy.orm import Session, sessionmaker

from devpulse.analysis.service import Verdict
from devpulse.posts.analysis_store import begin_analysis, finish_analysis
from devpulse.posts.store import record_solution
from tests.analysis.golden import palindrome_code
from tests.db.analysis_support import create_post, make_outcome
from tests.db.events import make_event

Sessions = sessionmaker[Session]


def analysed_post(
    sessions: Sessions,
    *,
    owner_id: str = "owner-1",
    verdict: Verdict = Verdict.READY,
    reasons: tuple[str, ...] = (),
    with_result: bool = True,
) -> int:
    """A Two Sum post that has been analysed, the way the analysis job leaves it."""
    post_id = create_post(sessions, owner_id=owner_id)
    outcome = make_outcome(verdict, reasons, with_result=with_result)
    with sessions.begin() as session:
        assert begin_analysis(session, post_id, 1) is not None
        assert finish_analysis(
            session, owner_id=owner_id, post_id=post_id, revision=1, outcome=outcome
        )
    return post_id


def palindrome_post(sessions: Sessions, *, owner_id: str = "owner-1") -> int:
    """A second problem, still waiting for analysis."""
    event = make_event(code=palindrome_code(), number=9, slug="palindrome-number")
    with sessions.begin() as session:
        return record_solution(session, owner_id=owner_id, event=event).post_id
