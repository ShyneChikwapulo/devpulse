from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from devpulse.core.events import SolutionEvent
from devpulse.db.models import Post, PostStatus
from devpulse.posts.store import RecordOutcome, RecordResult, record_solution
from tests.db.events import DEFAULT_TIME, make_event
from tests.db.pipeline import stored_posts
from tests.db.support import run_sql

Sessions = sessionmaker[Session]


def record(sessions: Sessions, event: SolutionEvent, owner_id: str = "owner-1") -> RecordResult:
    with sessions.begin() as session:
        return record_solution(session, owner_id=owner_id, event=event)


def get_post(sessions: Sessions, post_id: int) -> Post:
    with sessions() as session:
        post = session.get(Post, post_id)
    assert post is not None
    return post


def set_status(sessions: Sessions, post_id: int, status: str) -> None:
    run_sql(sessions, "UPDATE posts SET status = :status WHERE id = :id", status=status, id=post_id)


def test_a_new_solution_creates_a_post(sessions: Sessions) -> None:
    event = make_event()
    result = record(sessions, event)
    assert result.outcome is RecordOutcome.CREATED
    post = get_post(sessions, result.post_id)
    assert (post.owner_id, post.problem_key) == ("owner-1", "leetcode:0001:csharp")
    assert post.status == PostStatus.RECEIVED
    assert post.revision == 1
    assert post.content_hash == event.content_hash
    assert post.source_occurred_at == event.occurred_at
    assert SolutionEvent.model_validate(post.event) == event


def test_the_same_content_again_changes_nothing(sessions: Sessions) -> None:
    first = record(sessions, make_event())
    second = record(sessions, make_event())
    assert second == RecordResult(first.post_id, RecordOutcome.UNCHANGED)
    assert get_post(sessions, first.post_id).revision == 1
    assert len(stored_posts(sessions)) == 1


def test_formatting_noise_is_not_a_revision(sessions: Sessions) -> None:
    record(sessions, make_event(code="class A {\n}"))
    noisy = record(sessions, make_event(code="\r\nclass A {   \r\n}\r\n\r\n"))
    assert noisy.outcome is RecordOutcome.UNCHANGED


def test_changed_code_is_a_revision_of_the_same_post(sessions: Sessions) -> None:
    first = record(sessions, make_event())
    later = DEFAULT_TIME + timedelta(hours=1)
    changed = make_event(code="class B {\n}", occurred_at=later)
    second = record(sessions, changed)
    assert second == RecordResult(first.post_id, RecordOutcome.REVISED)
    post = get_post(sessions, first.post_id)
    assert post.revision == 2
    assert post.content_hash == changed.content_hash
    assert post.source_occurred_at == later
    assert SolutionEvent.model_validate(post.event).submission.code == "class B {\n}"


def test_a_revision_returns_a_ready_post_to_received(sessions: Sessions) -> None:
    first = record(sessions, make_event())
    set_status(sessions, first.post_id, PostStatus.READY.value)
    record(sessions, make_event(code="class B {\n}"))
    assert get_post(sessions, first.post_id).status == PostStatus.RECEIVED


def test_a_revision_leaves_a_publishing_post_alone(sessions: Sessions) -> None:
    first = record(sessions, make_event())
    set_status(sessions, first.post_id, PostStatus.PUBLISHING.value)
    record(sessions, make_event(code="class B {\n}"))
    post = get_post(sessions, first.post_id)
    assert post.status == PostStatus.PUBLISHING
    assert post.revision == 2


def test_an_older_event_is_ignored(sessions: Sessions) -> None:
    first_event = make_event()
    first = record(sessions, first_event)
    older = make_event(code="class Old {\n}", occurred_at=DEFAULT_TIME - timedelta(hours=1))
    result = record(sessions, older)
    assert result == RecordResult(first.post_id, RecordOutcome.OUTDATED)
    post = get_post(sessions, first.post_id)
    assert post.content_hash == first_event.content_hash
    assert post.revision == 1


def test_an_event_at_the_same_moment_is_not_outdated(sessions: Sessions) -> None:
    record(sessions, make_event())
    result = record(sessions, make_event(code="class B {\n}"))
    assert result.outcome is RecordOutcome.REVISED


def test_each_language_is_its_own_post(sessions: Sessions) -> None:
    record(sessions, make_event(language="csharp"))
    record(sessions, make_event(language="python"))
    keys = [post.problem_key for post in stored_posts(sessions)]
    assert keys == ["leetcode:0001:csharp", "leetcode:0001:python"]


def test_each_owner_has_their_own_posts(sessions: Sessions) -> None:
    first = record(sessions, make_event(), owner_id="owner-1")
    second = record(sessions, make_event(), owner_id="owner-2")
    assert first.outcome is RecordOutcome.CREATED
    assert second.outcome is RecordOutcome.CREATED
    assert first.post_id != second.post_id


def test_concurrent_identical_events_store_one_post(sessions: Sessions) -> None:
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: record(sessions, make_event()), range(8)))
    outcomes = [result.outcome for result in results]
    assert outcomes.count(RecordOutcome.CREATED) == 1
    assert outcomes.count(RecordOutcome.UNCHANGED) == 7
    assert len(stored_posts(sessions)) == 1


def test_every_status_is_accepted_and_an_unknown_one_is_refused(sessions: Sessions) -> None:
    created = record(sessions, make_event())
    for status in PostStatus:
        set_status(sessions, created.post_id, status.value)
    with pytest.raises(IntegrityError):
        set_status(sessions, created.post_id, "bogus")
