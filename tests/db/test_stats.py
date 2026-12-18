from pathlib import Path

import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session, sessionmaker

from devpulse.db.models import (
    Analysis,
    DeliveryStatus,
    Job,
    JobStatus,
    LinkedInDelivery,
    Post,
    PostStatus,
    Publication,
)
from devpulse.stats.cli import main
from devpulse.stats.service import FALLBACK_MARK, Stats, collect_stats, format_stats
from tests.db.env import isolate_worker_environment
from tests.db.publish_support import NOW, OWNER, approved_post

Sessions = sessionmaker[Session]


def add_a_published_post_with_everything(sessions: Sessions) -> int:
    post_id = approved_post(sessions)
    with sessions.begin() as session:
        session.execute(
            update(Post).where(Post.id == post_id).values(status=PostStatus.PUBLISHED.value)
        )
        publication = Publication(
            owner_id=OWNER,
            repository="owner/portfolio",
            base_branch="main",
            branch="devpulse/test",
            title="a title",
            body="a body",
            opened_at=NOW,
            status="merged",
        )
        session.add(publication)
        session.flush()
        session.add(
            LinkedInDelivery(
                owner_id=OWNER,
                post_id=post_id,
                publication_id=publication.id,
                status=DeliveryStatus.SENT.value,
            )
        )
        session.add(
            Job(
                owner_id=OWNER,
                kind="analyse",
                payload={},
                status=JobStatus.SUCCEEDED.value,
                attempts=2,
            )
        )
        session.add(
            Job(
                owner_id=OWNER, kind="analyse", payload={}, status=JobStatus.DEAD.value, attempts=12
            )
        )
        session.add(
            Analysis(
                owner_id=OWNER,
                post_id=post_id,
                revision=2,
                outcome="needs_review",
                result=None,
                reasons=[f"the answer came from the {FALLBACK_MARK}, so it needs a human look"],
                provider="gemini+cloudflare",
                model="@cf/meta/llama-3.3-70b-instruct-fp8-fast",
                prompt_version="test",
            )
        )
    return post_id


def test_an_empty_database_has_nothing_to_report(sessions: Sessions) -> None:
    with sessions() as session:
        stats = collect_stats(session, OWNER)
    assert stats.posts == 0
    assert stats.first_post_at is None
    assert stats.median_analysis_minutes is None
    assert format_stats(stats, NOW) == ("no posts yet",)


def test_every_count_is_read_from_its_table(sessions: Sessions) -> None:
    add_a_published_post_with_everything(sessions)
    with sessions() as session:
        stats = collect_stats(session, OWNER)
    assert (stats.posts, stats.published, stats.linkedin_sent) == (1, 1, 1)
    assert (stats.analyses, stats.flagged, stats.fallback_answers) == (2, 1, 1)
    assert (stats.jobs, stats.jobs_retried, stats.jobs_dead) == (2, 1, 1)
    assert stats.languages == {"csharp": 1}
    assert stats.difficulties == {"Easy": 1}
    assert stats.median_analysis_minutes is not None
    assert stats.median_analysis_minutes >= 0


def test_another_owners_rows_are_not_counted(sessions: Sessions) -> None:
    add_a_published_post_with_everything(sessions)
    with sessions() as session:
        stats = collect_stats(session, "someone-else")
    assert stats.posts == 0
    assert stats.analyses == 0
    assert stats.jobs == 0


def test_the_lines_show_the_figures_and_no_text_of_a_post() -> None:
    stats = Stats(
        posts=10,
        published=8,
        first_post_at=NOW.replace(day=1),
        linkedin_sent=7,
        analyses=12,
        flagged=3,
        fallback_answers=1,
        jobs=40,
        jobs_retried=5,
        jobs_dead=0,
        median_analysis_minutes=31.4,
        languages={"python": 2, "csharp": 6},
        difficulties={"Hard": 1, "Easy": 4, "Medium": 3},
    )
    lines = format_stats(stats, NOW)
    assert lines == (
        "posts: 10 received, 8 published to the portfolio",
        "linkedin: 7 post(s) sent",
        "running for 8 day(s) since the first post",
        "analysis: 12 model answer(s), 9 passed every rule (75%), 3 held for a human look",
        "fallback provider: answered 1 time(s)",
        "background jobs: 40 run, 5 needed more than one attempt and still succeeded, 0 gave up",
        "median time from receiving a solution to a finished analysis: 31 minute(s)",
        "published by language: csharp 6, python 2",
        "published by difficulty: Easy 4, Medium 3, Hard 1",
    )


def test_the_command_prints_the_counts(
    sessions: Sessions,
    database_url: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    isolate_worker_environment(monkeypatch, tmp_path, database_url)
    approved_post(sessions)
    assert main([], now=NOW) == 0
    out = capsys.readouterr().out
    assert "posts: 1 received, 0 published to the portfolio" in out
    assert "analysis: 1 model answer(s), 1 passed every rule (100%)" in out


def test_without_a_database_the_command_says_what_to_set(
    database_url: str,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    isolate_worker_environment(monkeypatch, tmp_path, database_url)
    monkeypatch.delenv("DEVPULSE_DATABASE_URL")
    assert main([], now=NOW) == 2
    assert "DEVPULSE_DATABASE_URL" in capsys.readouterr().err
