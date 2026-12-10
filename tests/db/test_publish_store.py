from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy.orm import Session, sessionmaker

from devpulse.publish.errors import PublishRejected
from devpulse.publish.model import PullRequest
from devpulse.publish.store import (
    Created,
    PublicationRecord,
    abandon_publication,
    count_created_between,
    create_publication,
    finish_publication,
    list_publications,
    load_publication,
    mark_open,
)
from tests.db.analysis_support import analysis_rows, get_post, revise_post
from tests.db.publish_support import NOW, OWNER, approved_post, long_code
from tests.db.support import run_sql

Sessions = sessionmaker[Session]
ZONE = ZoneInfo("Africa/Johannesburg")
REPOSITORY = "owner/portfolio"


def create(
    sessions: Sessions, *, max_posts: int = 3, now: datetime = NOW, owner_id: str = OWNER
) -> Created:
    with sessions.begin() as session:
        return create_publication(
            session,
            owner_id,
            repository=REPOSITORY,
            base_branch="main",
            opened_at=now,
            zone=ZONE,
            max_posts=max_posts,
        )


def created_id(sessions: Sessions, **kwargs: object) -> int:
    created = create(sessions, **kwargs)  # type: ignore[arg-type]
    assert created.publication_id is not None
    return created.publication_id


def load(sessions: Sessions, publication_id: int) -> PublicationRecord:
    with sessions() as session:
        record = load_publication(session, publication_id)
    assert record is not None
    return record


def open_it(sessions: Sessions, publication_id: int, number: int = 1) -> None:
    pull = PullRequest(number, f"https://example.test/pull/{number}", "open", False)
    with sessions.begin() as session:
        mark_open(session, publication_id, pull)


def finish(sessions: Sessions, publication_id: int, *, merged: bool) -> dict[int, str]:
    with sessions.begin() as session:
        return finish_publication(session, publication_id, merged=merged)


def count(sessions: Sessions, start: datetime, end: datetime) -> int:
    with sessions() as session:
        return count_created_between(session, OWNER, start, end)


def test_a_publication_snapshots_the_approved_posts_and_marks_them_publishing(
    sessions: Sessions,
) -> None:
    first = approved_post(sessions)
    second = approved_post(sessions, number=2, slug="add-two-numbers")
    created = create(sessions)
    assert created.publication_id is not None
    assert (created.count, created.excluded) == (2, ())
    record = load(sessions, created.publication_id)
    assert record.status == "opening"
    assert record.branch == f"devpulse/2026-12-09-p{record.id}"
    assert record.title == "Add 2 LeetCode posts (2026-12-09)"
    assert (record.repository, record.base_branch) == (REPOSITORY, "main")
    assert (record.pr_number, record.pr_url) == (None, None)
    assert record.opened_at == NOW
    assert [post.post_id for post in record.posts] == [first, second]
    assert all(post.revision == 1 for post in record.posts)
    assert record.posts[0].event.problem_key == "leetcode:0001:csharp"
    assert record.posts[0].result.approach_name == "Brute force with nested loops"
    assert record.posts[0].analysis_id == analysis_rows(sessions)[0].id
    assert [get_post(sessions, post_id).status for post_id in (first, second)] == [
        "publishing",
        "publishing",
    ]


def test_the_branch_date_is_the_local_date_not_the_utc_date(sessions: Sessions) -> None:
    approved_post(sessions)
    late = datetime(2026, 12, 9, 23, 30, tzinfo=UTC)
    publication_id = created_id(sessions, now=late)
    assert load(sessions, publication_id).branch == f"devpulse/2026-12-10-p{publication_id}"


def test_no_more_posts_than_the_limit_are_taken(sessions: Sessions) -> None:
    ids = [approved_post(sessions, number=n, slug=f"p{n}") for n in (1, 2, 3)]
    created = create(sessions, max_posts=2)
    assert created.count == 2
    assert [get_post(sessions, post_id).status for post_id in ids] == [
        "publishing",
        "publishing",
        "approved",
    ]


def test_nothing_approved_means_no_publication(sessions: Sessions) -> None:
    assert create(sessions) == Created(None, 0, ())


def test_only_the_owners_own_posts_are_taken(sessions: Sessions) -> None:
    other = approved_post(sessions, owner_id="someone-else")
    assert create(sessions).publication_id is None
    assert get_post(sessions, other).status == "approved"


def test_code_that_cannot_fit_on_cards_is_marked_failed_and_the_rest_goes_ahead(
    sessions: Sessions,
) -> None:
    good = approved_post(sessions)
    huge = approved_post(sessions, number=2, slug="huge", code=long_code(5000))
    created = create(sessions)
    assert created.count == 1
    assert [item.post_id for item in created.excluded] == [huge]
    assert "cannot be shown on cards" in created.excluded[0].reason
    assert get_post(sessions, huge).status == "failed"
    assert get_post(sessions, good).status == "publishing"


def test_a_post_that_was_already_published_is_left_alone(sessions: Sessions) -> None:
    post_id = approved_post(sessions)
    publication_id = created_id(sessions)
    open_it(sessions, publication_id)
    finish(sessions, publication_id, merged=True)
    assert get_post(sessions, post_id).status == "published"
    run_sql(sessions, "UPDATE posts SET status = 'approved'")
    again = create(sessions)
    assert again.publication_id is None
    assert [item.post_id for item in again.excluded] == [post_id]
    assert "already published" in again.excluded[0].reason
    assert get_post(sessions, post_id).status == "approved"


def test_a_publication_that_was_closed_leaves_its_posts_free_to_publish_again(
    sessions: Sessions,
) -> None:
    approved_post(sessions)
    first = created_id(sessions)
    open_it(sessions, first)
    finish(sessions, first, merged=False)
    run_sql(sessions, "UPDATE posts SET status = 'approved'")
    assert create(sessions).count == 1


def test_a_merge_publishes_the_posts_and_closes_the_publication(sessions: Sessions) -> None:
    post_id = approved_post(sessions)
    publication_id = created_id(sessions)
    open_it(sessions, publication_id, number=5)
    record = load(sessions, publication_id)
    assert (record.status, record.pr_number, record.pr_url) == (
        "open",
        5,
        "https://example.test/pull/5",
    )
    assert finish(sessions, publication_id, merged=True) == {post_id: "published"}
    assert get_post(sessions, post_id).status == "published"
    assert load(sessions, publication_id).status == "merged"


def test_closing_without_merging_makes_the_posts_ready_for_a_fresh_approval(
    sessions: Sessions,
) -> None:
    post_id = approved_post(sessions)
    publication_id = created_id(sessions)
    open_it(sessions, publication_id)
    assert finish(sessions, publication_id, merged=False) == {post_id: "ready"}
    assert load(sessions, publication_id).status == "closed"


def test_a_post_revised_while_its_pull_request_was_open_goes_back_to_received(
    sessions: Sessions,
) -> None:
    post_id = approved_post(sessions)
    publication_id = created_id(sessions)
    revise_post(sessions, owner_id=OWNER)
    post = get_post(sessions, post_id)
    assert (post.revision, post.status) == (2, "publishing")
    open_it(sessions, publication_id)
    assert finish(sessions, publication_id, merged=True) == {post_id: "received"}
    revise_post(sessions, owner_id=OWNER)


def test_finishing_does_nothing_unless_the_publication_is_open(sessions: Sessions) -> None:
    approved_post(sessions)
    publication_id = created_id(sessions)
    assert finish(sessions, publication_id, merged=True) == {}
    assert load(sessions, publication_id).status == "opening"
    assert finish(sessions, 999, merged=True) == {}


def test_abandoning_a_publication_frees_its_posts(sessions: Sessions) -> None:
    post_id = approved_post(sessions)
    publication_id = created_id(sessions)
    with sessions.begin() as session:
        assert abandon_publication(session, OWNER, publication_id) == {post_id: "approved"}
    assert get_post(sessions, post_id).status == "approved"
    assert load(sessions, publication_id).status == "failed"
    assert create(sessions).count == 1


def test_a_revised_post_of_an_abandoned_publication_goes_to_received(sessions: Sessions) -> None:
    post_id = approved_post(sessions)
    publication_id = created_id(sessions)
    revise_post(sessions, owner_id=OWNER)
    with sessions.begin() as session:
        assert abandon_publication(session, OWNER, publication_id) == {post_id: "received"}


def test_only_a_publication_that_never_opened_can_be_abandoned(sessions: Sessions) -> None:
    approved_post(sessions)
    publication_id = created_id(sessions)
    open_it(sessions, publication_id)
    with sessions.begin() as session, pytest.raises(PublishRejected, match="is open.*sync"):
        abandon_publication(session, OWNER, publication_id)
    with sessions.begin() as session, pytest.raises(PublishRejected, match="does not exist"):
        abandon_publication(session, OWNER, 999)
    with sessions.begin() as session, pytest.raises(PublishRejected, match="does not exist"):
        abandon_publication(session, "someone-else", publication_id)


def test_publications_are_counted_by_day_and_abandoned_ones_do_not_count(
    sessions: Sessions,
) -> None:
    approved_post(sessions)
    publication_id = created_id(sessions)
    start = NOW.replace(hour=0, minute=0, second=0)
    day = timedelta(days=1)
    assert count(sessions, start, start + day) == 1
    assert count(sessions, start - day, start) == 0
    with sessions.begin() as session:
        abandon_publication(session, OWNER, publication_id)
    assert count(sessions, start, start + day) == 0


def test_publications_can_be_listed_by_status(sessions: Sessions) -> None:
    approved_post(sessions)
    approved_post(sessions, number=2, slug="two")
    first = created_id(sessions, max_posts=1)
    second = created_id(sessions, max_posts=1)
    open_it(sessions, first)
    with sessions() as session:
        everything = list_publications(session, OWNER)
        opening = list_publications(session, OWNER, ["opening"])
        none = list_publications(session, OWNER, ["merged"])
    assert [record.id for record in everything] == [first, second]
    assert [record.id for record in opening] == [second]
    assert none == []
