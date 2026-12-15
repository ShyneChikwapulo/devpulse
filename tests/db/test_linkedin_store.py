from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from devpulse.db.models import DeliveryStatus
from devpulse.linkedin.store import (
    claim_next,
    list_deliveries,
    mark_create_started,
    mark_failed,
    mark_pending,
    mark_sent,
    mark_uncertain,
    queue_deliveries,
    recover_stalled,
    resolve_uncertain,
)
from devpulse.publish.errors import PublishRejected
from devpulse.publish.model import PullRequest
from devpulse.publish.store import create_publication, finish_publication, mark_open
from tests.db.publish_support import NOW, OWNER, Sessions, approved_post

ZONE = ZoneInfo("Africa/Johannesburg")
LONG_AGO = datetime(2000, 1, 1, tzinfo=UTC)
LATER = NOW + timedelta(hours=1)


def publish(sessions: Sessions, *, number: int, slug: str, merged: bool = True) -> int:
    """Approve a post, open its pull request and record that it was merged or closed."""
    post_id = approved_post(sessions, number=number, slug=slug)
    with sessions.begin() as session:
        created = create_publication(
            session,
            OWNER,
            repository="owner/name",
            base_branch="main",
            opened_at=NOW,
            zone=ZONE,
            max_posts=3,
        )
        publication_id = created.publication_id
        assert publication_id is not None
        pull = PullRequest(
            number=number, url="https://example.invalid/pull", state="open", merged=False
        )
        mark_open(session, publication_id, pull)
    with sessions.begin() as session:
        finish_publication(session, publication_id, merged=merged)
    return post_id


def queue(sessions: Sessions, since: datetime = LONG_AGO) -> int:
    with sessions.begin() as session:
        return queue_deliveries(session, OWNER, since=since)


def claim(sessions: Sessions) -> int:
    with sessions.begin() as session:
        record = claim_next(session, OWNER, now=NOW)
    assert record is not None
    return record.id


def states(sessions: Sessions) -> list[tuple[int, str]]:
    with sessions() as session:
        return [(item.post_id, item.status) for item in list_deliveries(session, OWNER)]


def test_a_merged_post_gets_one_pending_delivery_and_running_again_adds_nothing(
    sessions: Sessions,
) -> None:
    post_id = publish(sessions, number=1, slug="two-sum")
    assert queue(sessions) == 1
    assert queue(sessions) == 0
    assert states(sessions) == [(post_id, "pending")]


def test_a_pull_request_closed_without_merging_is_never_queued(sessions: Sessions) -> None:
    publish(sessions, number=1, slug="two-sum", merged=False)
    assert queue(sessions) == 0
    assert states(sessions) == []


def test_only_pull_requests_merged_since_the_date_are_queued(sessions: Sessions) -> None:
    publish(sessions, number=1, slug="two-sum")
    assert queue(sessions, since=datetime.now(UTC) + timedelta(days=1)) == 0
    assert queue(sessions, since=datetime.now(UTC) - timedelta(days=1)) == 1


def test_another_owner_has_nothing_queued(sessions: Sessions) -> None:
    publish(sessions, number=1, slug="two-sum")
    with sessions.begin() as session:
        assert queue_deliveries(session, "someone-else", since=LONG_AGO) == 0


def test_a_sent_post_is_not_queued_again(sessions: Sessions) -> None:
    publish(sessions, number=1, slug="two-sum")
    queue(sessions)
    delivery_id = claim(sessions)
    with sessions.begin() as session:
        mark_sent(session, delivery_id, post_urn="urn:li:share:1", now=NOW)
    assert queue(sessions) == 0
    assert [status for _, status in states(sessions)] == ["sent"]


def test_claiming_takes_the_oldest_pending_one_and_counts_the_attempt(
    sessions: Sessions,
) -> None:
    first = publish(sessions, number=1, slug="two-sum")
    second = publish(sessions, number=2, slug="add-two-numbers")
    queue(sessions)
    with sessions.begin() as session:
        record = claim_next(session, OWNER, now=NOW)
    assert record is not None
    assert (record.post_id, record.status, record.attempts) == (first, "sending", 1)
    assert record.create_started_at is None
    assert states(sessions) == [(first, "sending"), (second, "pending")]
    claim(sessions)
    with sessions.begin() as session:
        assert claim_next(session, OWNER, now=NOW) is None


def test_the_outcomes_are_recorded(sessions: Sessions) -> None:
    publish(sessions, number=1, slug="two-sum")
    publish(sessions, number=2, slug="add-two-numbers")
    publish(sessions, number=3, slug="longest-substring")
    queue(sessions)
    ids = [claim(sessions), claim(sessions), claim(sessions)]
    with sessions.begin() as session:
        mark_sent(session, ids[0], post_urn="urn:li:share:1", now=NOW)
        mark_failed(session, ids[1], error="rejected", now=NOW)
        mark_uncertain(session, ids[2], error="timed out", now=NOW)
    with sessions() as session:
        records = list_deliveries(session, OWNER)
    assert [item.status for item in records] == ["sent", "failed", "uncertain"]
    assert records[0].post_urn == "urn:li:share:1"
    assert [item.last_error for item in records] == [None, "rejected", "timed out"]


def test_a_delivery_that_nothing_was_created_for_goes_back_to_pending(sessions: Sessions) -> None:
    publish(sessions, number=1, slug="two-sum")
    queue(sessions)
    delivery_id = claim(sessions)
    with sessions.begin() as session:
        mark_pending(session, delivery_id, error="token expired", now=NOW)
    with sessions() as session:
        record = list_deliveries(session, OWNER, [DeliveryStatus.PENDING])[0]
    assert (record.status, record.attempts, record.last_error) == ("pending", 1, "token expired")
    claim(sessions)
    with sessions() as session:
        assert list_deliveries(session, OWNER)[0].attempts == 2


def test_an_outcome_cannot_be_recorded_for_a_delivery_that_is_not_sending(
    sessions: Sessions,
) -> None:
    publish(sessions, number=1, slug="two-sum")
    queue(sessions)
    with sessions() as session:
        delivery_id = list_deliveries(session, OWNER)[0].id
    with sessions.begin() as session:
        with pytest.raises(PublishRejected, match="is pending, not sending"):
            mark_sent(session, delivery_id, post_urn=None, now=NOW)
        with pytest.raises(PublishRejected, match="does not exist"):
            mark_failed(session, delivery_id + 100, error="x", now=NOW)


def test_a_stopped_run_is_settled_by_whether_the_create_call_had_started(
    sessions: Sessions,
) -> None:
    publish(sessions, number=1, slug="two-sum")
    publish(sessions, number=2, slug="add-two-numbers")
    queue(sessions)
    before_create = claim(sessions)
    during_create = claim(sessions)
    with sessions.begin() as session:
        mark_create_started(session, during_create, now=NOW)
    with sessions.begin() as session:
        assert recover_stalled(session, OWNER, now=NOW, older_than=timedelta(minutes=15)) == (0, 0)
    with sessions.begin() as session:
        result = recover_stalled(session, OWNER, now=LATER, older_than=timedelta(minutes=15))
    assert result == (1, 1)
    with sessions() as session:
        by_id = {item.id: item for item in list_deliveries(session, OWNER)}
    assert by_id[before_create].status == "pending"
    assert by_id[during_create].status == "uncertain"
    assert by_id[during_create].last_error is not None


def test_the_owner_can_record_an_uncertain_delivery_as_sent_or_try_it_again(
    sessions: Sessions,
) -> None:
    publish(sessions, number=1, slug="two-sum")
    publish(sessions, number=2, slug="add-two-numbers")
    queue(sessions)
    ids = [claim(sessions), claim(sessions)]
    with sessions.begin() as session:
        for delivery_id in ids:
            mark_uncertain(session, delivery_id, error="timed out", now=NOW)
    with sessions.begin() as session:
        resolve_uncertain(session, OWNER, ids[0], sent=True, now=LATER)
        resolve_uncertain(session, OWNER, ids[1], sent=False, now=LATER)
    with sessions() as session:
        records = list_deliveries(session, OWNER)
    assert [item.status for item in records] == ["sent", "pending"]
    assert records[0].last_error is None
    with (
        sessions.begin() as session,
        pytest.raises(PublishRejected, match="is sent, not uncertain"),
    ):
        resolve_uncertain(session, OWNER, ids[0], sent=True, now=LATER)
