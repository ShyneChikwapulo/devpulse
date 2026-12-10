import dataclasses
from collections.abc import Callable
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy.orm import Session, sessionmaker

from devpulse.analysis.providers import LLMProvider
from devpulse.jobs.analyse import AnalysisProcessor
from devpulse.jobs.handlers import DeliveryProcessor
from devpulse.jobs.kinds import ANALYSE_POST, PROCESS_DELIVERY
from devpulse.jobs.worker import Handler, Worker
from devpulse.publish.github import PortfolioRepository
from devpulse.render.png import Rasterizer
from devpulse.tick.runner import TickConfig, run_tick
from tests.analysis.fakes import ScriptedProvider
from tests.analysis.golden import analysis, as_json, claim, opinion
from tests.db.analysis_support import get_post
from tests.db.events import leethub_files
from tests.db.pipeline import ALLOWED, sequence_push, store_delivery, stored_posts
from tests.db.publish_support import NOW
from tests.ingestion.leethub.test_github import FakeReader
from tests.publish import fake_github as gh
from tests.publish.fakes import FakeRasterizer

Sessions = sessionmaker[Session]
OWNER = "owner-1"
ZONE = ZoneInfo("Africa/Johannesburg")
LATE = NOW.replace(hour=15, minute=31)


def config(**changes: Any) -> TickConfig:
    base = TickConfig(
        owner_id=OWNER,
        zone=ZONE,
        publish_at=time(15, 30),
        auto_approve=True,
        queue_analysis=True,
        analysis_retry=timedelta(minutes=30),
        base_branch="main",
        max_posts=3,
        max_per_day=1,
    )
    return dataclasses.replace(base, **changes)


def good_replies() -> list[str | Exception]:
    log_n = claim("O(log n)", [10, 14], "The loop divides x by ten each time.")
    return [as_json(analysis(time_complexity=log_n)), as_json(opinion(time="O(log n)"))]


def make_worker(sessions: Sessions, fixtures_dir: Path, provider: LLMProvider) -> Worker:
    reader = FakeReader(leethub_files(fixtures_dir))
    processor = DeliveryProcessor(
        sessions, lambda repository: reader, allowed_repository=ALLOWED, queue_analysis=True
    )
    handlers: dict[str, Handler] = {
        PROCESS_DELIVERY: processor,
        ANALYSE_POST: AnalysisProcessor(sessions, provider),
    }
    return Worker(sessions, handlers, worker_id="tick-test")


def repo_for(handler: Callable[[httpx.Request], httpx.Response]) -> PortfolioRepository:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return PortfolioRepository(f"{gh.OWNER}/{gh.NAME}", gh.TOKEN, client=client)


def tick(
    worker: Worker,
    sessions: Sessions,
    repo: PortfolioRepository | None,
    *,
    now: datetime = NOW,
    cfg: TickConfig | None = None,
    rasterizer: Rasterizer | None = None,
) -> tuple[str, ...]:
    return run_tick(
        worker,
        sessions,
        cfg or config(),
        repository=repo,
        rasterizer=rasterizer or FakeRasterizer(),
        now=now,
    )


def only_post_id(sessions: Sessions) -> int:
    (post,) = stored_posts(sessions)
    return post.id


def test_a_pushed_solution_goes_from_push_to_published(
    sessions: Sessions, fixtures_dir: Path
) -> None:
    store_delivery(sessions, sequence_push())
    fake = gh.FakeGitHub(base_files={"README.md": b"hello"})
    repo = repo_for(fake)
    worker = make_worker(sessions, fixtures_dir, ScriptedProvider(good_replies()))
    early = tick(worker, sessions, repo)
    post_id = only_post_id(sessions)
    assert f"approved post(s) {post_id}" in early
    assert get_post(sessions, post_id).status == "approved"
    assert fake.pulls == []
    late = tick(worker, sessions, repo, now=LATE)
    assert any("opened pull request #1 with 1 post(s)" in line for line in late)
    assert get_post(sessions, post_id).status == "publishing"
    (pull,) = fake.pulls
    files = fake.branch_files(pull["head"]["ref"])
    assert "src/content/feed/2026-12-09-leetcode-0009-palindrome-number-csharp.md" in files
    assert tick(worker, sessions, repo, now=LATE) == ()
    assert len(fake.pulls) == 1
    fake.merge(1)
    merged = tick(worker, sessions, repo, now=LATE)
    assert f"pull request #1 is merged: post {post_id} published" in merged
    assert get_post(sessions, post_id).status == "published"


def test_nothing_is_published_before_the_slot(sessions: Sessions, fixtures_dir: Path) -> None:
    store_delivery(sessions, sequence_push())
    fake = gh.FakeGitHub()
    worker = make_worker(sessions, fixtures_dir, ScriptedProvider(good_replies()))
    tick(worker, sessions, repo_for(fake), now=NOW.replace(hour=15, minute=29))
    assert get_post(sessions, only_post_id(sessions)).status == "approved"
    assert fake.pulls == []


def test_without_auto_approval_a_ready_post_waits_for_a_person(
    sessions: Sessions, fixtures_dir: Path
) -> None:
    store_delivery(sessions, sequence_push())
    fake = gh.FakeGitHub()
    worker = make_worker(sessions, fixtures_dir, ScriptedProvider(good_replies()))
    lines = tick(worker, sessions, repo_for(fake), now=LATE, cfg=config(auto_approve=False))
    assert not any("approved" in line for line in lines)
    assert get_post(sessions, only_post_id(sessions)).status == "ready"
    assert fake.pulls == []


def test_a_closed_pull_request_is_not_proposed_again(
    sessions: Sessions, fixtures_dir: Path
) -> None:
    store_delivery(sessions, sequence_push())
    fake = gh.FakeGitHub()
    repo = repo_for(fake)
    worker = make_worker(sessions, fixtures_dir, ScriptedProvider(good_replies()))
    tick(worker, sessions, repo, now=LATE)
    post_id = only_post_id(sessions)
    fake.close(1)
    closed = tick(worker, sessions, repo, now=LATE)
    assert f"pull request #1 is closed: post {post_id} ready" in closed
    for _ in range(2):
        tick(worker, sessions, repo, now=LATE)
    assert get_post(sessions, post_id).status == "ready"
    assert len(fake.pulls) == 1


def test_a_failing_stage_is_reported_and_the_next_tick_finishes_the_job(
    sessions: Sessions, fixtures_dir: Path
) -> None:
    store_delivery(sessions, sequence_push())
    fake = gh.FakeGitHub()
    state = {"down": True}

    def flaky(request: httpx.Request) -> httpx.Response:
        if state["down"]:
            return httpx.Response(503, json={"message": "unavailable"})
        return fake(request)

    repo = repo_for(flaky)
    worker = make_worker(sessions, fixtures_dir, ScriptedProvider(good_replies()))
    lines = tick(worker, sessions, repo, now=LATE)
    post_id = only_post_id(sessions)
    assert any(line.startswith("publishing failed: PublishUnavailable") for line in lines)
    assert any(line == f"approved post(s) {post_id}" for line in lines)
    assert get_post(sessions, post_id).status == "publishing"
    assert fake.pulls == []
    state["down"] = False
    early = tick(worker, sessions, repo, now=NOW)
    assert any("finished publication" in line for line in early)
    assert len(fake.pulls) == 1


def test_without_a_repository_nothing_is_published_but_the_rest_still_runs(
    sessions: Sessions, fixtures_dir: Path
) -> None:
    store_delivery(sessions, sequence_push())
    worker = make_worker(sessions, fixtures_dir, ScriptedProvider(good_replies()))
    lines = tick(worker, sessions, None, now=LATE)
    post_id = only_post_id(sessions)
    assert f"approved post(s) {post_id}" in lines
    assert get_post(sessions, post_id).status == "approved"


def test_with_nothing_to_do_a_tick_says_nothing(sessions: Sessions, fixtures_dir: Path) -> None:
    worker = make_worker(sessions, fixtures_dir, ScriptedProvider([]))
    assert tick(worker, sessions, repo_for(gh.FakeGitHub()), now=LATE) == ()
