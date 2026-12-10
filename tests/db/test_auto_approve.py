from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session, sessionmaker

from devpulse.analysis.schema import AnalysisResult
from devpulse.analysis.service import Verdict
from devpulse.publish.auto import auto_approve
from devpulse.publish.model import PullRequest
from devpulse.publish.store import create_publication, finish_publication, mark_open
from devpulse.review import service
from tests.analysis.golden import analysis
from tests.db.analysis_support import get_post
from tests.db.publish_support import NOW, OWNER, approved_post
from tests.db.review_support import analysed_post, palindrome_post

Sessions = sessionmaker[Session]


def approve(sessions: Sessions, owner_id: str = OWNER) -> list[int]:
    with sessions.begin() as session:
        return auto_approve(session, owner_id)


def test_a_ready_post_with_no_reasons_is_approved(sessions: Sessions) -> None:
    post_id = analysed_post(sessions, owner_id=OWNER)
    assert approve(sessions) == [post_id]
    assert get_post(sessions, post_id).status == "approved"


def test_a_second_pass_finds_nothing_more(sessions: Sessions) -> None:
    analysed_post(sessions, owner_id=OWNER)
    approve(sessions)
    assert approve(sessions) == []


def test_a_post_that_needs_review_is_never_approved(sessions: Sessions) -> None:
    post_id = analysed_post(
        sessions, owner_id=OWNER, verdict=Verdict.NEEDS_REVIEW, reasons=("the caption is empty",)
    )
    assert approve(sessions) == []
    assert get_post(sessions, post_id).status == "needs_review"


def test_a_post_that_was_not_analysed_is_left_alone(sessions: Sessions) -> None:
    post_id = palindrome_post(sessions, owner_id=OWNER)
    assert approve(sessions) == []
    assert get_post(sessions, post_id).status == "received"


def test_only_the_owners_own_posts_are_approved(sessions: Sessions) -> None:
    other = analysed_post(sessions, owner_id="someone-else")
    assert approve(sessions) == []
    assert get_post(sessions, other).status == "ready"


def test_a_post_that_a_person_edited_counts_as_decided(sessions: Sessions) -> None:
    post_id = analysed_post(
        sessions, owner_id=OWNER, verdict=Verdict.NEEDS_REVIEW, reasons=("unclear",)
    )
    with sessions.begin() as session:
        service.edit(session, OWNER, post_id, AnalysisResult.model_validate(analysis()))
    assert get_post(sessions, post_id).status == "ready"
    assert approve(sessions) == [post_id]


def test_a_post_whose_pull_request_was_closed_is_not_approved_again(sessions: Sessions) -> None:
    post_id = approved_post(sessions)
    with sessions.begin() as session:
        created = create_publication(
            session,
            OWNER,
            repository="owner/portfolio",
            base_branch="main",
            opened_at=NOW,
            zone=ZoneInfo("Africa/Johannesburg"),
            max_posts=3,
        )
        assert created.publication_id is not None
        publication_id = created.publication_id
        mark_open(session, publication_id, PullRequest(1, "https://example.test/1", "open", False))
    with sessions.begin() as session:
        assert finish_publication(session, publication_id, merged=False) == {post_id: "ready"}
    assert approve(sessions) == []
    assert get_post(sessions, post_id).status == "ready"
