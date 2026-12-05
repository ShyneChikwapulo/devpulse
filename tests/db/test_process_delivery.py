from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session, sessionmaker

from devpulse.core.events import SolutionEvent
from devpulse.db.models import JobStatus, PostStatus
from devpulse.ingestion.github.contents import GitHubError
from devpulse.ingestion.leethub.builder import RepositoryReader
from devpulse.jobs.handlers import DeliveryProcessor
from devpulse.jobs.kinds import PROCESS_DELIVERY
from devpulse.jobs.queue import ClaimedJob
from devpulse.jobs.worker import Worker
from tests.db.events import leethub_files
from tests.db.pipeline import (
    ALLOWED,
    STAMP,
    TWO_SUM,
    queue_job_for,
    sequence_push,
    store_delivery,
    store_raw_delivery,
    stored_posts,
)
from tests.db.support import get_job
from tests.ingestion.github.payloads import (
    ROOT_README,
    SHA_SOLUTION,
    SHA_TOPICS,
    SOLUTION,
    commit,
    push,
)
from tests.ingestion.leethub.test_github import FakeReader

Sessions = sessionmaker[Session]


class DownReader:
    def read_text(self, path: str, ref: str) -> str:
        raise GitHubError("GitHub is down")


@pytest.fixture
def files(fixtures_dir: Path) -> dict[str, str]:
    return leethub_files(fixtures_dir)


def processor_for(
    sessions: Sessions, reader: RepositoryReader, allowed: str | None = ALLOWED
) -> DeliveryProcessor:
    return DeliveryProcessor(sessions, lambda repository: reader, allowed_repository=allowed)


def worker_for(sessions: Sessions, processor: DeliveryProcessor) -> Worker:
    return Worker(sessions, {PROCESS_DELIVERY: processor}, worker_id="w1")


def test_a_leethub_push_becomes_a_post_with_its_topics(
    sessions: Sessions, files: dict[str, str]
) -> None:
    store_delivery(sessions, sequence_push())
    result = worker_for(sessions, processor_for(sessions, FakeReader(files))).run_once()
    assert result is not None
    assert result.status == JobStatus.SUCCEEDED
    (post,) = stored_posts(sessions)
    event = SolutionEvent.model_validate(post.event)
    assert post.problem_key == "leetcode:0009:csharp"
    assert post.status == PostStatus.RECEIVED
    assert event.problem.title == "Palindrome Number"
    assert event.problem.topics == ("Math",)
    assert event.provenance.commit_sha == SHA_TOPICS


def test_processing_a_delivery_again_changes_nothing(
    sessions: Sessions, files: dict[str, str]
) -> None:
    store_delivery(sessions, sequence_push())
    processor = processor_for(sessions, FakeReader(files))
    assert worker_for(sessions, processor).run_once() is not None
    again = ClaimedJob(1, "owner-1", PROCESS_DELIVERY, {"delivery_id": "d-1"}, 2, 5)
    processor(again)
    (post,) = stored_posts(sessions)
    assert post.revision == 1


def test_a_later_push_with_changed_code_revises_the_post(
    sessions: Sessions, files: dict[str, str]
) -> None:
    processor = processor_for(sessions, FakeReader(files))
    worker = worker_for(sessions, processor)
    store_delivery(sessions, sequence_push(), "d-1")
    assert worker.run_once() is not None
    files[SOLUTION] = files[SOLUTION].replace("reversed", "backwards")
    later = push([commit(SHA_SOLUTION, "2026-10-18T10:00:00+02:00", modified=[SOLUTION])])
    store_delivery(sessions, later, "d-2")
    assert worker.run_once() is not None
    (post,) = stored_posts(sessions)
    assert post.revision == 2
    assert "backwards" in SolutionEvent.model_validate(post.event).submission.code


def test_one_broken_solution_does_not_lose_the_other(
    sessions: Sessions, files: dict[str, str]
) -> None:
    del files["0001-two-sum/README.md"]
    payload = push([commit(SHA_SOLUTION, STAMP, added=[SOLUTION, TWO_SUM])])
    store_delivery(sessions, payload)
    result = worker_for(sessions, processor_for(sessions, FakeReader(files))).run_once()
    assert result is not None
    assert result.status == JobStatus.DEAD
    assert [post.problem_key for post in stored_posts(sessions)] == ["leetcode:0009:csharp"]
    assert TWO_SUM in (get_job(sessions, result.job_id).last_error or "")


def test_a_github_outage_leaves_the_job_for_a_retry(sessions: Sessions) -> None:
    store_delivery(sessions, sequence_push())
    result = worker_for(sessions, processor_for(sessions, DownReader())).run_once()
    assert result is not None
    assert result.status == JobStatus.QUEUED
    job = get_job(sessions, result.job_id)
    assert job.attempts == 1
    assert "GitHub is down" in (job.last_error or "")
    assert stored_posts(sessions) == []


def test_an_unknown_delivery_is_dead_at_once(sessions: Sessions) -> None:
    queue_job_for(sessions, "ghost")
    result = worker_for(sessions, processor_for(sessions, FakeReader({}))).run_once()
    assert result is not None
    assert result.status == JobStatus.DEAD
    assert "ghost" in (get_job(sessions, result.job_id).last_error or "")


def test_a_job_without_a_delivery_id_is_dead_at_once(sessions: Sessions) -> None:
    from tests.db.support import add_job

    add_job(sessions, kind=PROCESS_DELIVERY, payload={})
    result = worker_for(sessions, processor_for(sessions, FakeReader({}))).run_once()
    assert result is not None
    assert result.status == JobStatus.DEAD


def test_a_payload_that_is_not_a_push_is_dead_at_once(sessions: Sessions) -> None:
    store_raw_delivery(sessions, "d-x", {"zen": "not a push"})
    queue_job_for(sessions, "d-x")
    result = worker_for(sessions, processor_for(sessions, FakeReader({}))).run_once()
    assert result is not None
    assert result.status == JobStatus.DEAD
    assert "usable push" in (get_job(sessions, result.job_id).last_error or "")


def test_a_push_to_another_branch_succeeds_without_posts(sessions: Sessions) -> None:
    payload: dict[str, Any] = push(
        [commit(SHA_SOLUTION, STAMP, added=[SOLUTION])], ref="refs/heads/x"
    )
    store_delivery(sessions, payload)
    result = worker_for(sessions, processor_for(sessions, FakeReader({}))).run_once()
    assert result is not None
    assert result.status == JobStatus.SUCCEEDED
    assert stored_posts(sessions) == []


def test_a_push_that_changes_no_solution_succeeds_without_posts(sessions: Sessions) -> None:
    store_delivery(sessions, push([commit(SHA_TOPICS, STAMP, modified=[ROOT_README])]))
    result = worker_for(sessions, processor_for(sessions, FakeReader({}))).run_once()
    assert result is not None
    assert result.status == JobStatus.SUCCEEDED
    assert stored_posts(sessions) == []


def test_a_push_from_an_unexpected_repository_is_dead(
    sessions: Sessions, files: dict[str, str]
) -> None:
    store_delivery(sessions, sequence_push())
    processor = processor_for(sessions, FakeReader(files), allowed="someone/else")
    result = worker_for(sessions, processor).run_once()
    assert result is not None
    assert result.status == JobStatus.DEAD
    assert stored_posts(sessions) == []
