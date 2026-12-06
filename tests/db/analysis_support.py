from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from devpulse.analysis.prompt import PROMPT_VERSION
from devpulse.analysis.schema import AnalysisResult
from devpulse.analysis.service import AnalysisOutcome, Verdict
from devpulse.db.models import Analysis, Post
from devpulse.posts.store import record_solution
from tests.analysis.golden import analysis, two_sum_code
from tests.db.events import DEFAULT_TIME, make_event

Sessions = sessionmaker[Session]


def make_outcome(
    verdict: Verdict = Verdict.READY,
    reasons: tuple[str, ...] = (),
    *,
    with_result: bool = True,
) -> AnalysisOutcome:
    return AnalysisOutcome(
        verdict=verdict,
        result=AnalysisResult.model_validate(analysis()) if with_result else None,
        reasons=reasons,
        provider="scripted",
        model="scripted-1",
        prompt_version=PROMPT_VERSION,
        input_tokens=200,
        output_tokens=100,
    )


def create_post(sessions: Sessions, owner_id: str = "owner-1") -> int:
    event = make_event(code=two_sum_code())
    with sessions.begin() as session:
        return record_solution(session, owner_id=owner_id, event=event).post_id


def revise_post(sessions: Sessions, owner_id: str = "owner-1") -> int:
    event = make_event(code="class B {\n}", occurred_at=DEFAULT_TIME + timedelta(hours=1))
    with sessions.begin() as session:
        return record_solution(session, owner_id=owner_id, event=event).post_id


def get_post(sessions: Sessions, post_id: int) -> Post:
    with sessions() as session:
        post = session.get(Post, post_id)
    assert post is not None
    return post


def analysis_rows(sessions: Sessions) -> list[Analysis]:
    with sessions() as session:
        return list(session.scalars(select(Analysis).order_by(Analysis.id)))
