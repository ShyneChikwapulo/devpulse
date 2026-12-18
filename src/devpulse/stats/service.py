from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from statistics import median
from typing import Any

from sqlalchemy import ColumnElement, Text, cast, func, or_, select
from sqlalchemy.orm import Session

from devpulse.db.models import (
    Analysis,
    Base,
    DeliveryStatus,
    Job,
    JobStatus,
    LinkedInDelivery,
    Post,
    PostStatus,
)

FALLBACK_MARK = "fallback provider"
FALLBACK_MODEL_PREFIX = "@cf/"
DIFFICULTY_ORDER = ("Easy", "Medium", "Hard")


@dataclass(frozen=True)
class Stats:
    """Counts only. Nothing here may hold a title, a link or any text of a post."""

    posts: int
    published: int
    first_post_at: datetime | None
    linkedin_sent: int
    analyses: int
    flagged: int
    fallback_answers: int
    jobs: int
    jobs_retried: int
    jobs_dead: int
    median_analysis_minutes: float | None
    languages: dict[str, int]
    difficulties: dict[str, int]


def _count(session: Session, model: type[Base], *conditions: ColumnElement[bool]) -> int:
    statement = select(func.count()).select_from(model).where(*conditions)
    return session.scalar(statement) or 0


def _difficulty(event: dict[str, Any]) -> str:
    problem = event.get("problem")
    value = problem.get("difficulty") if isinstance(problem, dict) else None
    return value if isinstance(value, str) else "Unrated"


def collect_stats(session: Session, owner_id: str) -> Stats:
    """Read the counts of one owner from the database. Nothing is written."""
    posts = Post.owner_id == owner_id
    analyses = Analysis.owner_id == owner_id
    jobs = Job.owner_id == owner_id
    fallback = or_(
        Analysis.model.like(f"{FALLBACK_MODEL_PREFIX}%"),
        cast(Analysis.reasons, Text).like(f"%{FALLBACK_MARK}%"),
    )
    languages: Counter[str] = Counter()
    difficulties: Counter[str] = Counter()
    published_rows = session.execute(
        select(Post.problem_key, Post.event).where(posts, Post.status == PostStatus.PUBLISHED.value)
    ).all()
    for problem_key, event in published_rows:
        languages[problem_key.rsplit(":", 1)[-1]] += 1
        difficulties[_difficulty(event)] += 1
    timing = session.execute(
        select(Post.created_at, func.min(Analysis.created_at))
        .join(Analysis, Analysis.post_id == Post.id)
        .where(posts)
        .group_by(Post.id, Post.created_at)
    ).all()
    minutes = [
        max((analysed - received).total_seconds() / 60, 0.0)
        for received, analysed in timing
        if analysed is not None
    ]
    return Stats(
        posts=_count(session, Post, posts),
        published=_count(session, Post, posts, Post.status == PostStatus.PUBLISHED.value),
        first_post_at=session.scalar(select(func.min(Post.created_at)).where(posts)),
        linkedin_sent=_count(
            session,
            LinkedInDelivery,
            LinkedInDelivery.owner_id == owner_id,
            LinkedInDelivery.status == DeliveryStatus.SENT.value,
        ),
        analyses=_count(session, Analysis, analyses),
        flagged=_count(session, Analysis, analyses, Analysis.outcome == "needs_review"),
        fallback_answers=_count(session, Analysis, analyses, fallback),
        jobs=_count(session, Job, jobs),
        jobs_retried=_count(
            session, Job, jobs, Job.status == JobStatus.SUCCEEDED.value, Job.attempts > 1
        ),
        jobs_dead=_count(session, Job, jobs, Job.status == JobStatus.DEAD.value),
        median_analysis_minutes=median(minutes) if minutes else None,
        languages=dict(languages),
        difficulties=dict(difficulties),
    )


def _ranked(counts: dict[str, int], order: tuple[str, ...] = ()) -> str:
    if order:
        items = sorted(
            counts.items(),
            key=lambda item: (order.index(item[0]) if item[0] in order else len(order), item[0]),
        )
    else:
        items = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    return ", ".join(f"{name} {count}" for name, count in items)


def format_stats(stats: Stats, now: datetime) -> tuple[str, ...]:
    """The counts as short lines of text. The log of a public repository may show them."""
    if stats.posts == 0:
        return ("no posts yet",)
    lines = [
        f"posts: {stats.posts} received, {stats.published} published to the portfolio",
        f"linkedin: {stats.linkedin_sent} post(s) sent",
    ]
    if stats.first_post_at is not None:
        days = max((now - stats.first_post_at).days, 0)
        lines.append(f"running for {days} day(s) since the first post")
    if stats.analyses:
        passed = stats.analyses - stats.flagged
        share = round(100 * passed / stats.analyses)
        lines.append(
            f"analysis: {stats.analyses} model answer(s), {passed} passed every rule "
            f"({share}%), {stats.flagged} held for a human look"
        )
    lines.append(f"fallback provider: answered {stats.fallback_answers} time(s)")
    lines.append(
        f"background jobs: {stats.jobs} run, {stats.jobs_retried} needed more than one "
        f"attempt and still succeeded, {stats.jobs_dead} gave up"
    )
    if stats.median_analysis_minutes is not None:
        lines.append(
            "median time from receiving a solution to a finished analysis: "
            f"{stats.median_analysis_minutes:.0f} minute(s)"
        )
    if stats.languages:
        lines.append(f"published by language: {_ranked(stats.languages)}")
    if stats.difficulties:
        lines.append(f"published by difficulty: {_ranked(stats.difficulties, DIFFICULTY_ORDER)}")
    return tuple(lines)
