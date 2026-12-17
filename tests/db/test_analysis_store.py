from sqlalchemy.orm import Session, sessionmaker

from devpulse.analysis.service import AnalysisOutcome, Verdict
from devpulse.core.events import SolutionEvent
from devpulse.db.models import JobStatus, PostStatus
from devpulse.jobs.kinds import ANALYSE_MAX_ATTEMPTS, ANALYSE_POST
from devpulse.posts.analysis_store import (
    begin_analysis,
    finish_analysis,
    queue_pending_analyses,
    reset_analysis,
)
from tests.db.analysis_support import (
    analysis_rows,
    create_post,
    get_post,
    make_outcome,
    revise_post,
)
from tests.db.support import all_jobs, run_sql

Sessions = sessionmaker[Session]


def begin(sessions: Sessions, post_id: int, revision: int = 1) -> SolutionEvent | None:
    with sessions.begin() as session:
        return begin_analysis(session, post_id, revision)


def finish(
    sessions: Sessions,
    post_id: int,
    revision: int = 1,
    outcome: AnalysisOutcome | None = None,
) -> bool:
    with sessions.begin() as session:
        return finish_analysis(
            session,
            owner_id="owner-1",
            post_id=post_id,
            revision=revision,
            outcome=outcome or make_outcome(),
        )


def reset(sessions: Sessions, post_id: int, revision: int = 1) -> None:
    with sessions.begin() as session:
        reset_analysis(session, post_id, revision)


def set_status(sessions: Sessions, post_id: int, status: str) -> None:
    run_sql(sessions, "UPDATE posts SET status = :status WHERE id = :id", status=status, id=post_id)


def test_beginning_marks_the_post_analysing_and_returns_its_event(sessions: Sessions) -> None:
    post_id = create_post(sessions)
    event = begin(sessions, post_id)
    assert event is not None
    assert event.problem_key == "leetcode:0001:csharp"
    assert get_post(sessions, post_id).status == PostStatus.ANALYSING


def test_beginning_can_be_repeated_after_a_crash(sessions: Sessions) -> None:
    post_id = create_post(sessions)
    assert begin(sessions, post_id) is not None
    assert begin(sessions, post_id) is not None


def test_beginning_does_nothing_for_another_revision_or_a_missing_post(sessions: Sessions) -> None:
    post_id = create_post(sessions)
    assert begin(sessions, post_id, revision=2) is None
    assert get_post(sessions, post_id).status == PostStatus.RECEIVED
    assert begin(sessions, post_id + 1000) is None


def test_beginning_does_nothing_once_the_post_has_moved_on(sessions: Sessions) -> None:
    post_id = create_post(sessions)
    for status in (PostStatus.READY, PostStatus.NEEDS_REVIEW, PostStatus.PUBLISHED):
        set_status(sessions, post_id, status.value)
        assert begin(sessions, post_id) is None


def test_resetting_returns_an_analysing_post_to_received(sessions: Sessions) -> None:
    post_id = create_post(sessions)
    begin(sessions, post_id)
    reset(sessions, post_id)
    assert get_post(sessions, post_id).status == PostStatus.RECEIVED


def test_resetting_leaves_other_states_and_revisions_alone(sessions: Sessions) -> None:
    post_id = create_post(sessions)
    set_status(sessions, post_id, PostStatus.READY.value)
    reset(sessions, post_id)
    assert get_post(sessions, post_id).status == PostStatus.READY
    set_status(sessions, post_id, PostStatus.ANALYSING.value)
    reset(sessions, post_id, revision=2)
    assert get_post(sessions, post_id).status == PostStatus.ANALYSING


def test_finishing_stores_the_analysis_and_makes_the_post_ready(sessions: Sessions) -> None:
    post_id = create_post(sessions)
    begin(sessions, post_id)
    assert finish(sessions, post_id)
    assert get_post(sessions, post_id).status == PostStatus.READY
    (row,) = analysis_rows(sessions)
    assert (row.owner_id, row.post_id, row.revision, row.outcome) == (
        "owner-1",
        post_id,
        1,
        "ready",
    )
    assert (row.provider, row.model) == ("scripted", "scripted-1")
    assert row.prompt_version
    assert row.reasons == []
    assert row.usage == {"input_tokens": 200, "output_tokens": 100}
    assert row.result is not None
    assert row.result["approach_name"] == "Brute force with nested loops"


def test_finishing_with_doubts_needs_review_and_keeps_the_reasons(sessions: Sessions) -> None:
    post_id = create_post(sessions)
    begin(sessions, post_id)
    outcome = make_outcome(Verdict.NEEDS_REVIEW, ("the two opinions disagree",))
    assert finish(sessions, post_id, outcome=outcome)
    assert get_post(sessions, post_id).status == PostStatus.NEEDS_REVIEW
    assert analysis_rows(sessions)[0].reasons == ["the two opinions disagree"]


def test_an_unreadable_answer_is_stored_without_a_result(sessions: Sessions) -> None:
    post_id = create_post(sessions)
    begin(sessions, post_id)
    outcome = make_outcome(Verdict.NEEDS_REVIEW, ("could not be read",), with_result=False)
    assert finish(sessions, post_id, outcome=outcome)
    assert analysis_rows(sessions)[0].result is None


def test_an_analysis_of_old_code_is_discarded_after_a_revision(sessions: Sessions) -> None:
    post_id = create_post(sessions)
    begin(sessions, post_id)
    revise_post(sessions)
    assert not finish(sessions, post_id, revision=1)
    assert analysis_rows(sessions) == []
    post = get_post(sessions, post_id)
    assert (post.revision, post.status) == (2, PostStatus.RECEIVED)


def test_finishing_needs_the_post_to_be_analysing(sessions: Sessions) -> None:
    post_id = create_post(sessions)
    assert not finish(sessions, post_id)
    assert analysis_rows(sessions) == []


def test_deleting_a_post_deletes_its_analyses(sessions: Sessions) -> None:
    post_id = create_post(sessions)
    begin(sessions, post_id)
    finish(sessions, post_id)
    run_sql(sessions, "DELETE FROM posts WHERE id = :id", id=post_id)
    assert analysis_rows(sessions) == []


def queue(sessions: Sessions, owner_id: str = "owner-1") -> int:
    with sessions.begin() as session:
        return queue_pending_analyses(session, owner_id)


def test_only_received_posts_are_queued_and_only_once(sessions: Sessions) -> None:
    received = create_post(sessions)
    other = create_post(sessions, owner_id="owner-2")
    assert queue(sessions) == 1
    (job,) = all_jobs(sessions)
    assert job.kind == ANALYSE_POST
    assert job.max_attempts == ANALYSE_MAX_ATTEMPTS
    assert job.payload == {"post_id": received, "revision": 1}
    assert job.owner_id == "owner-1"
    assert queue(sessions) == 0
    assert queue(sessions, owner_id="owner-2") == 1
    assert get_post(sessions, other).owner_id == "owner-2"


def test_posts_that_are_not_received_are_not_queued(sessions: Sessions) -> None:
    post_id = create_post(sessions)
    set_status(sessions, post_id, PostStatus.ANALYSING.value)
    assert queue(sessions) == 0
    set_status(sessions, post_id, PostStatus.READY.value)
    assert queue(sessions) == 0


def test_a_post_whose_job_died_can_be_queued_again(sessions: Sessions) -> None:
    create_post(sessions)
    assert queue(sessions) == 1
    run_sql(sessions, "UPDATE jobs SET status = :status", status=JobStatus.DEAD.value)
    assert queue(sessions) == 1
    assert len(all_jobs(sessions)) == 2
