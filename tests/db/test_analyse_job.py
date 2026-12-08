from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.orm import Session, sessionmaker

from devpulse.analysis.providers import (
    LLMProvider,
    ProviderRateLimited,
    ProviderRejected,
    ProviderReply,
    ProviderRequest,
    ProviderUnavailable,
)
from devpulse.db.models import JobStatus, PostStatus
from devpulse.jobs.analyse import AnalysisProcessor
from devpulse.jobs.kinds import ANALYSE_POST
from devpulse.jobs.worker import Worker
from tests.analysis.fakes import ScriptedProvider
from tests.analysis.golden import analysis, as_json, opinion
from tests.db.analysis_support import analysis_rows, create_post, get_post, revise_post
from tests.db.support import add_job, get_job

Sessions = sessionmaker[Session]


def analyse_worker(
    sessions: Sessions, provider: LLMProvider, *, second_opinion: bool = True
) -> Worker:
    processor = AnalysisProcessor(sessions, provider, second_opinion=second_opinion)
    return Worker(sessions, {ANALYSE_POST: processor}, worker_id="w1")


def queue(sessions: Sessions, post_id: int, revision: int = 1) -> int:
    return add_job(sessions, kind=ANALYSE_POST, payload={"post_id": post_id, "revision": revision})


def good_replies() -> list[str | Exception]:
    return [as_json(analysis()), as_json(opinion())]


def test_a_correct_analysis_makes_the_post_ready(sessions: Sessions) -> None:
    post_id = create_post(sessions)
    job_id = queue(sessions, post_id)
    result = analyse_worker(sessions, ScriptedProvider(good_replies())).run_once()
    assert result is not None
    assert result.status == JobStatus.SUCCEEDED
    assert get_job(sessions, job_id).status == JobStatus.SUCCEEDED
    assert get_post(sessions, post_id).status == PostStatus.READY
    (row,) = analysis_rows(sessions)
    assert (row.outcome, row.provider, row.model) == ("ready", "scripted", "scripted-1")
    assert row.usage == {"input_tokens": 200, "output_tokens": 100}


def test_a_disagreeing_second_opinion_makes_the_post_need_review(sessions: Sessions) -> None:
    post_id = create_post(sessions)
    queue(sessions, post_id)
    provider = ScriptedProvider([as_json(analysis()), as_json(opinion(time="O(n)"))])
    analyse_worker(sessions, provider).run_once()
    assert get_post(sessions, post_id).status == PostStatus.NEEDS_REVIEW
    (row,) = analysis_rows(sessions)
    assert any("disagree" in reason for reason in row.reasons)


def test_the_second_opinion_can_be_switched_off(sessions: Sessions) -> None:
    post_id = create_post(sessions)
    queue(sessions, post_id)
    provider = ScriptedProvider([as_json(analysis())])
    analyse_worker(sessions, provider, second_opinion=False).run_once()
    assert len(provider.requests) == 1
    assert get_post(sessions, post_id).status == PostStatus.READY


def test_a_rate_limit_postpones_the_job_without_using_an_attempt(sessions: Sessions) -> None:
    post_id = create_post(sessions)
    job_id = queue(sessions, post_id)
    provider = ScriptedProvider([ProviderRateLimited("slow down", 120.0)])
    result = analyse_worker(sessions, provider).run_once()
    assert result is not None
    assert result.status == JobStatus.QUEUED
    job = get_job(sessions, job_id)
    assert job.attempts == 0
    assert "rate limited" in (job.last_error or "")
    assert job.run_after - datetime.now(UTC) > timedelta(seconds=100)
    assert get_post(sessions, post_id).status == PostStatus.RECEIVED
    assert analysis_rows(sessions) == []


def test_a_rate_limit_without_a_hint_waits_a_long_time(sessions: Sessions) -> None:
    post_id = create_post(sessions)
    job_id = queue(sessions, post_id)
    analyse_worker(sessions, ScriptedProvider([ProviderRateLimited("daily limit")])).run_once()
    assert get_job(sessions, job_id).run_after - datetime.now(UTC) > timedelta(minutes=14)


def test_an_unreachable_provider_retries_with_backoff(sessions: Sessions) -> None:
    post_id = create_post(sessions)
    job_id = queue(sessions, post_id)
    provider = ScriptedProvider([ProviderUnavailable("boom")])
    result = analyse_worker(sessions, provider).run_once()
    assert result is not None
    assert result.status == JobStatus.QUEUED
    job = get_job(sessions, job_id)
    assert job.attempts == 1
    assert "ProviderUnavailable: boom" in (job.last_error or "")
    assert get_post(sessions, post_id).status == PostStatus.RECEIVED


def test_a_rejected_request_makes_the_job_dead_and_frees_the_post(sessions: Sessions) -> None:
    post_id = create_post(sessions)
    job_id = queue(sessions, post_id)
    provider = ScriptedProvider([ProviderRejected("bad credentials")])
    result = analyse_worker(sessions, provider).run_once()
    assert result is not None
    assert result.status == JobStatus.DEAD
    assert "bad credentials" in (get_job(sessions, job_id).last_error or "")
    assert get_post(sessions, post_id).status == PostStatus.RECEIVED


def test_a_job_for_an_old_revision_does_nothing(sessions: Sessions) -> None:
    post_id = create_post(sessions)
    queue(sessions, post_id, revision=5)
    provider = ScriptedProvider([])
    result = analyse_worker(sessions, provider).run_once()
    assert result is not None
    assert result.status == JobStatus.SUCCEEDED
    assert provider.requests == []
    assert get_post(sessions, post_id).status == PostStatus.RECEIVED


def test_a_job_for_a_missing_post_does_nothing(sessions: Sessions) -> None:
    queue(sessions, 4242)
    result = analyse_worker(sessions, ScriptedProvider([])).run_once()
    assert result is not None
    assert result.status == JobStatus.SUCCEEDED


@pytest.mark.parametrize(
    "payload",
    [{}, {"post_id": 1}, {"post_id": "1", "revision": 1}, {"post_id": True, "revision": 1}],
)
def test_a_job_with_a_bad_payload_is_dead_at_once(
    sessions: Sessions, payload: dict[str, object]
) -> None:
    add_job(sessions, kind=ANALYSE_POST, payload=payload)
    result = analyse_worker(sessions, ScriptedProvider([])).run_once()
    assert result is not None
    assert result.status == JobStatus.DEAD


class ReviseWhileThinking:
    """A provider that revises the post the first time it is asked, as a new push would."""

    name = "reviser"

    def __init__(self, sessions: Sessions) -> None:
        self._sessions = sessions
        self._revised = False

    def generate(self, request: ProviderRequest) -> ProviderReply:
        if not self._revised:
            self._revised = True
            revise_post(self._sessions)
        return ProviderReply(text=as_json(analysis()), model="m")


def test_an_analysis_is_discarded_when_the_post_is_revised_meanwhile(sessions: Sessions) -> None:
    post_id = create_post(sessions)
    job_id = queue(sessions, post_id)
    worker = analyse_worker(sessions, ReviseWhileThinking(sessions), second_opinion=False)
    result = worker.run_once()
    assert result is not None
    assert result.status == JobStatus.SUCCEEDED
    assert get_job(sessions, job_id).status == JobStatus.SUCCEEDED
    assert analysis_rows(sessions) == []
    post = get_post(sessions, post_id)
    assert (post.revision, post.status) == (2, PostStatus.RECEIVED)


def test_a_failing_second_opinion_keeps_the_first_analysis_and_does_not_fail_the_job(
    sessions: Sessions,
) -> None:
    post_id = create_post(sessions)
    job_id = queue(sessions, post_id)
    provider = ScriptedProvider([as_json(analysis()), ProviderUnavailable("boom")])
    result = analyse_worker(sessions, provider).run_once()
    assert result is not None
    assert result.status == JobStatus.SUCCEEDED
    assert get_job(sessions, job_id).attempts == 1
    assert get_post(sessions, post_id).status == PostStatus.NEEDS_REVIEW
    (row,) = analysis_rows(sessions)
    assert row.outcome == "needs_review"
    assert row.result is not None
    assert any("second opinion was unavailable" in reason for reason in row.reasons)
    assert len(provider.requests) == 2
