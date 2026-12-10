from collections.abc import Callable
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy.orm import Session, sessionmaker

from devpulse.publish.errors import PublishUnavailable
from devpulse.publish.github import PortfolioRepository
from devpulse.publish.runner import PublishReport, run_publish, sync_publications
from devpulse.publish.store import PublicationRecord, list_publications
from devpulse.render.png import RasterError, Rasterizer
from tests.db.analysis_support import get_post
from tests.db.publish_support import NOW, OWNER, approved_post, long_code
from tests.publish import fake_github as gh
from tests.publish.fakes import FakeRasterizer

Sessions = sessionmaker[Session]
ZONE = ZoneInfo("Africa/Johannesburg")
Handler = Callable[[httpx.Request], httpx.Response]
MARKDOWN = "src/content/feed/2026-12-09-leetcode-0001-two-sum-csharp.md"
IMAGE = "public/feed/leetcode-0001-two-sum-csharp-1.webp"


def repo_for(handler: Handler) -> PortfolioRepository:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return PortfolioRepository(f"{gh.OWNER}/{gh.NAME}", gh.TOKEN, client=client)


def publish(
    sessions: Sessions,
    repo: PortfolioRepository,
    *,
    rasterizer: Rasterizer | None = None,
    now: datetime = NOW,
    force: bool = False,
    max_per_day: int = 1,
    max_posts: int = 3,
) -> PublishReport:
    return run_publish(
        sessions,
        repo,
        rasterizer or FakeRasterizer(),
        owner_id=OWNER,
        base_branch="main",
        zone=ZONE,
        now=now,
        max_posts=max_posts,
        max_per_day=max_per_day,
        force=force,
    )


def publications(sessions: Sessions) -> list[PublicationRecord]:
    with sessions() as session:
        return list_publications(session, OWNER)


def test_publishing_opens_one_pull_request_and_syncing_sees_the_merge(sessions: Sessions) -> None:
    post_id = approved_post(sessions)
    fake = gh.FakeGitHub(base_files={"README.md": b"hello"})
    repo = repo_for(fake)
    report = publish(sessions, repo)
    assert report.pull_request is not None
    assert report.pull_request.number == 1
    assert any("opened pull request #1 with 1 post(s)" in line for line in report.lines)
    pull = fake.pulls[0]
    assert pull["title"] == "Add LeetCode 1: Two Sum"
    assert "deploy preview" in pull["body"].lower()
    branch = pull["head"]["ref"]
    files = fake.branch_files(branch)
    assert set(files) == {"README.md", MARKDOWN, IMAGE}
    assert files["README.md"] == b"hello"
    assert files[MARKDOWN].decode("utf-8").startswith("---\ndate: 2026-12-09T11:08:20+02:00\n")
    assert files[IMAGE][:4] == b"RIFF"
    assert fake.branch_messages(branch)[0] == "feat(feed): add LeetCode 1: Two Sum (C#)"
    (record,) = publications(sessions)
    assert (record.status, record.pr_number, record.pr_url) == ("open", 1, pull["html_url"])
    assert record.branch == branch
    assert get_post(sessions, post_id).status == "publishing"
    assert [result.state for result in sync_publications(sessions, repo, OWNER)] == ["open"]
    assert get_post(sessions, post_id).status == "publishing"
    fake.merge(1)
    (result,) = sync_publications(sessions, repo, OWNER)
    assert (result.state, result.posts) == ("merged", ((post_id, "published"),))
    assert get_post(sessions, post_id).status == "published"
    assert publications(sessions)[0].status == "merged"
    assert sync_publications(sessions, repo, OWNER) == []


def test_a_pull_request_closed_without_merging_returns_its_posts_to_ready(
    sessions: Sessions,
) -> None:
    post_id = approved_post(sessions)
    fake = gh.FakeGitHub()
    repo = repo_for(fake)
    publish(sessions, repo)
    fake.close(1)
    (result,) = sync_publications(sessions, repo, OWNER)
    assert (result.state, result.posts) == ("closed", ((post_id, "ready"),))
    assert get_post(sessions, post_id).status == "ready"


def test_syncing_with_nothing_open_finds_nothing(sessions: Sessions) -> None:
    assert sync_publications(sessions, repo_for(gh.FakeGitHub()), OWNER) == []


def test_nothing_approved_means_nothing_is_written(sessions: Sessions) -> None:
    fake = gh.FakeGitHub()
    report = publish(sessions, repo_for(fake))
    assert report.lines == ("no approved posts to publish",)
    assert report.pull_request is None
    assert fake.count("POST") == 0


def test_posts_that_were_left_out_are_reported(sessions: Sessions) -> None:
    approved_post(sessions)
    huge = approved_post(sessions, number=2, slug="huge", code=long_code(5000))
    report = publish(sessions, repo_for(gh.FakeGitHub()))
    assert any(
        f"post {huge} left out: its code cannot be shown on cards" in line for line in report.lines
    )
    assert report.pull_request is not None


def test_a_github_failure_leaves_a_publication_that_the_next_run_finishes(
    sessions: Sessions,
) -> None:
    post_id = approved_post(sessions)
    fake = gh.FakeGitHub()
    state = {"fail": True}

    def flaky(request: httpx.Request) -> httpx.Response:
        if state["fail"] and request.method == "POST" and request.url.path.endswith("/git/blobs"):
            return httpx.Response(503, json={"message": "unavailable"})
        return fake(request)

    repo = repo_for(flaky)
    with pytest.raises(PublishUnavailable):
        publish(sessions, repo)
    (record,) = publications(sessions)
    assert (record.status, record.pr_number) == ("opening", None)
    assert get_post(sessions, post_id).status == "publishing"
    assert fake.pulls == []
    state["fail"] = False
    report = publish(sessions, repo)
    assert any(
        "finished publication" in line and "pull request #1" in line for line in report.lines
    )
    assert len(fake.pulls) == 1
    (record,) = publications(sessions)
    assert (record.status, record.pr_number) == ("open", 1)
    assert get_post(sessions, post_id).status == "publishing"


def test_a_browser_failure_also_leaves_a_publication_that_the_next_run_finishes(
    sessions: Sessions,
) -> None:
    approved_post(sessions)
    fake = gh.FakeGitHub()
    repo = repo_for(fake)
    broken = FakeRasterizer(error=RasterError("the fonts did not load"))
    with pytest.raises(PublishUnavailable, match="could not render card 1"):
        publish(sessions, repo, rasterizer=broken)
    assert publications(sessions)[0].status == "opening"
    assert fake.pulls == []
    assert publish(sessions, repo).pull_request is not None
    assert len(fake.pulls) == 1


def test_a_run_that_stopped_after_the_branch_was_made_only_opens_the_pull_request(
    sessions: Sessions,
) -> None:
    approved_post(sessions)
    fake = gh.FakeGitHub()
    state = {"fail": True}

    def flaky(request: httpx.Request) -> httpx.Response:
        if state["fail"] and request.method == "POST" and request.url.path.endswith("/pulls"):
            return httpx.Response(503, json={"message": "unavailable"})
        return fake(request)

    repo = repo_for(flaky)
    with pytest.raises(PublishUnavailable):
        publish(sessions, repo)
    (record,) = publications(sessions)
    assert record.branch in fake.refs
    state["fail"] = False
    objects = fake.count("POST", "/git/")
    assert publish(sessions, repo).pull_request is not None
    assert fake.count("POST", "/git/") == objects
    assert len(fake.pulls) == 1


def test_one_publication_a_day_unless_forced_and_never_more_than_three(sessions: Sessions) -> None:
    fake = gh.FakeGitHub()
    repo = repo_for(fake)
    approved_post(sessions, number=1, slug="a")
    assert publish(sessions, repo).pull_request is not None
    second = approved_post(sessions, number=2, slug="b")
    refused = publish(sessions, repo)
    assert refused.pull_request is None
    assert any("limit is 1" in line and "--force" in line for line in refused.lines)
    assert get_post(sessions, second).status == "approved"
    assert publish(sessions, repo, force=True).pull_request is not None
    approved_post(sessions, number=3, slug="c")
    assert publish(sessions, repo, force=True).pull_request is not None
    approved_post(sessions, number=4, slug="d")
    hard = publish(sessions, repo, force=True)
    assert hard.pull_request is None
    assert any("limit is 3" in line for line in hard.lines)
    assert "--force" not in " ".join(hard.lines)
    assert len(fake.pulls) == 3


def test_a_publication_from_yesterday_does_not_count_today(sessions: Sessions) -> None:
    repo = repo_for(gh.FakeGitHub())
    approved_post(sessions, number=1, slug="a")
    assert publish(sessions, repo, now=NOW - timedelta(days=1)).pull_request is not None
    approved_post(sessions, number=2, slug="b")
    assert publish(sessions, repo).pull_request is not None


def test_a_higher_daily_limit_allows_more(sessions: Sessions) -> None:
    repo = repo_for(gh.FakeGitHub())
    approved_post(sessions, number=1, slug="a")
    assert publish(sessions, repo, max_per_day=2).pull_request is not None
    approved_post(sessions, number=2, slug="b")
    assert publish(sessions, repo, max_per_day=2).pull_request is not None
