from collections.abc import Callable
from typing import Any

import pytest
from sqlalchemy.orm import Session, sessionmaker

from devpulse.analysis.schema import AnalysisResult
from devpulse.analysis.service import Verdict
from devpulse.db.models import PostStatus
from devpulse.review import service
from devpulse.review.service import ReviewError
from tests.analysis.golden import analysis
from tests.db.analysis_support import analysis_rows, create_post, get_post, revise_post
from tests.db.review_support import analysed_post, palindrome_post
from tests.db.support import run_sql

Sessions = sessionmaker[Session]
OWNER = "owner-1"


def call[T](sessions: Sessions, function: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    with sessions.begin() as session:
        return function(session, OWNER, *args, **kwargs)


def set_status(sessions: Sessions, post_id: int, status: PostStatus) -> None:
    run_sql(
        sessions,
        "UPDATE posts SET status = :status WHERE id = :id",
        status=status.value,
        id=post_id,
    )


def human_result(**overrides: Any) -> AnalysisResult:
    return AnalysisResult.model_validate(analysis(**overrides))


def test_the_list_shows_posts_in_order_with_their_complexities(sessions: Sessions) -> None:
    first = analysed_post(sessions)
    second = palindrome_post(sessions)
    summaries = call(sessions, service.list_posts)
    assert [item.id for item in summaries] == [first, second]
    assert (summaries[0].status, summaries[0].time_complexity, summaries[0].space_complexity) == (
        "ready",
        "O(n^2)",
        "O(1)",
    )
    assert summaries[0].title == "Two Sum"
    assert (summaries[1].status, summaries[1].time_complexity) == ("received", None)


def test_the_list_can_be_filtered_and_rejects_an_unknown_status(sessions: Sessions) -> None:
    analysed_post(sessions)
    palindrome_post(sessions)
    ready = call(sessions, service.list_posts, status="ready")
    assert [item.status for item in ready] == ["ready"]
    with pytest.raises(ReviewError, match="unknown status 'bogus'.*received"):
        call(sessions, service.list_posts, status="bogus")


def test_other_owners_posts_are_invisible(sessions: Sessions) -> None:
    other = analysed_post(sessions, owner_id="owner-2")
    assert call(sessions, service.list_posts) == []
    with pytest.raises(ReviewError, match=f"post {other} does not exist"):
        call(sessions, service.get_post, other)
    with pytest.raises(ReviewError, match="does not exist"):
        call(sessions, service.approve, other)


def test_a_post_shows_its_event_and_newest_analysis(sessions: Sessions) -> None:
    post_id = analysed_post(sessions)
    detail = call(sessions, service.get_post, post_id)
    assert detail.event.problem.title == "Two Sum"
    assert detail.analysis is not None
    assert detail.analysis.result is not None
    assert detail.analysis.result.approach_name == "Brute force with nested loops"
    assert (detail.analysis.provider, detail.analysis.outcome) == ("scripted", "ready")
    assert call(sessions, service.get_post, palindrome_post(sessions)).analysis is None
    with pytest.raises(ReviewError, match="does not exist"):
        call(sessions, service.get_post, 99999)


def test_a_ready_post_can_be_approved(sessions: Sessions) -> None:
    post_id = analysed_post(sessions)
    call(sessions, service.approve, post_id)
    assert get_post(sessions, post_id).status == PostStatus.APPROVED


def test_a_post_that_needs_review_is_approved_only_after_accepting_the_reasons(
    sessions: Sessions,
) -> None:
    post_id = analysed_post(
        sessions, verdict=Verdict.NEEDS_REVIEW, reasons=("the caption is empty",)
    )
    with pytest.raises(ReviewError, match="the caption is empty.*--accept-reasons"):
        call(sessions, service.approve, post_id)
    assert get_post(sessions, post_id).status == PostStatus.NEEDS_REVIEW
    call(sessions, service.approve, post_id, accept_reasons=True)
    assert get_post(sessions, post_id).status == PostStatus.APPROVED


def test_a_post_without_an_analysis_result_cannot_be_approved(sessions: Sessions) -> None:
    post_id = analysed_post(
        sessions, verdict=Verdict.NEEDS_REVIEW, reasons=("unreadable",), with_result=False
    )
    with pytest.raises(ReviewError, match="no analysis to publish"):
        call(sessions, service.approve, post_id, accept_reasons=True)


@pytest.mark.parametrize(
    "status", [PostStatus.RECEIVED, PostStatus.ANALYSING, PostStatus.PUBLISHED, PostStatus.SKIPPED]
)
def test_posts_in_other_states_cannot_be_approved(sessions: Sessions, status: PostStatus) -> None:
    post_id = analysed_post(sessions)
    set_status(sessions, post_id, status)
    with pytest.raises(ReviewError, match=f"is {status.value}"):
        call(sessions, service.approve, post_id)


def test_skipping_and_reopening(sessions: Sessions) -> None:
    post_id = analysed_post(sessions)
    call(sessions, service.skip, post_id)
    assert get_post(sessions, post_id).status == PostStatus.SKIPPED
    assert call(sessions, service.reopen, post_id) is PostStatus.NEEDS_REVIEW
    assert get_post(sessions, post_id).status == PostStatus.NEEDS_REVIEW


def test_reopening_a_post_that_was_never_analysed_returns_it_to_received(
    sessions: Sessions,
) -> None:
    post_id = palindrome_post(sessions)
    call(sessions, service.skip, post_id)
    assert call(sessions, service.reopen, post_id) is PostStatus.RECEIVED


def test_skip_and_reopen_refuse_the_wrong_states(sessions: Sessions) -> None:
    post_id = analysed_post(sessions)
    with pytest.raises(ReviewError, match="not skipped"):
        call(sessions, service.reopen, post_id)
    for status in (PostStatus.PUBLISHED, PostStatus.PUBLISHING, PostStatus.ANALYSING):
        set_status(sessions, post_id, status)
        with pytest.raises(ReviewError, match="cannot be skipped"):
            call(sessions, service.skip, post_id)


def test_an_edit_is_stored_as_a_new_human_analysis_and_keeps_the_history(
    sessions: Sessions,
) -> None:
    post_id = analysed_post(sessions)
    warnings = call(
        sessions,
        service.edit,
        post_id,
        human_result(caption="I check every pair. Would a hash map help?"),
    )
    assert warnings == []
    rows = analysis_rows(sessions)
    assert [(row.provider, row.model) for row in rows] == [
        ("scripted", "scripted-1"),
        ("human", "manual"),
    ]
    detail = call(sessions, service.get_post, post_id)
    assert detail.analysis is not None
    assert detail.analysis.provider == "human"
    assert detail.analysis.result is not None
    assert detail.analysis.result.caption == "I check every pair. Would a hash map help?"
    assert get_post(sessions, post_id).status == PostStatus.READY


def test_an_edit_is_not_blocked_by_the_rules_but_reports_them(sessions: Sessions) -> None:
    post_id = analysed_post(sessions)
    warnings = call(sessions, service.edit, post_id, human_result(caption="I solved this myself."))
    assert any("does not end with a question" in warning for warning in warnings)
    assert get_post(sessions, post_id).status == PostStatus.READY


def test_editing_an_approved_post_makes_it_ready_again(sessions: Sessions) -> None:
    post_id = analysed_post(sessions)
    call(sessions, service.approve, post_id)
    call(sessions, service.edit, post_id, human_result())
    assert get_post(sessions, post_id).status == PostStatus.READY


def test_a_post_that_needs_review_is_ready_after_an_edit(sessions: Sessions) -> None:
    post_id = analysed_post(
        sessions, verdict=Verdict.NEEDS_REVIEW, reasons=("unreadable",), with_result=False
    )
    call(sessions, service.edit, post_id, human_result())
    assert get_post(sessions, post_id).status == PostStatus.READY
    call(sessions, service.approve, post_id)


def test_a_post_still_waiting_for_analysis_cannot_be_edited(sessions: Sessions) -> None:
    post_id = create_post(sessions)
    with pytest.raises(ReviewError, match="is received"):
        call(sessions, service.edit, post_id, human_result())


def test_a_revised_post_needs_a_new_analysis_before_it_can_be_approved(sessions: Sessions) -> None:
    post_id = analysed_post(sessions)
    revise_post(sessions)
    post = get_post(sessions, post_id)
    assert (post.revision, post.status) == (2, PostStatus.RECEIVED)
    detail = call(sessions, service.get_post, post_id)
    assert detail.analysis is None
    with pytest.raises(ReviewError, match="is received"):
        call(sessions, service.approve, post_id)
