from contextlib import nullcontext
from datetime import UTC, datetime
from typing import cast

import pytest
from sqlalchemy.orm import Session, sessionmaker

from devpulse.notify.service import issue_title, notify_reviews
from devpulse.review.service import PostSummary

Sessions = sessionmaker[Session]


def summary(post_id: int, title: str = "Two Sum") -> PostSummary:
    return PostSummary(
        id=post_id,
        problem_key=f"leetcode-{post_id}",
        status="needs_review",
        revision=1,
        title=title,
        time_complexity=None,
        space_complexity=None,
        updated_at=datetime(2026, 12, 17, tzinfo=UTC),
    )


class FakeSink:
    def __init__(self, existing: set[str] | None = None) -> None:
        self.existing = existing or set()
        self.opened: list[tuple[str, str]] = []

    def has_issue(self, title: str) -> bool:
        return title in self.existing

    def open_issue(self, title: str, body: str) -> None:
        self.opened.append((title, body))
        self.existing.add(title)


@pytest.fixture
def fake_sessions() -> Sessions:
    return cast(Sessions, lambda: nullcontext())


def with_posts(monkeypatch: pytest.MonkeyPatch, posts: list[PostSummary]) -> list[str | None]:
    statuses: list[str | None] = []

    def fake_list(
        session: object, owner_id: str, *, status: str | None = None
    ) -> list[PostSummary]:
        statuses.append(status)
        return posts

    monkeypatch.setattr("devpulse.notify.service.list_posts", fake_list)
    return statuses


def test_every_post_that_needs_review_gets_one_issue(
    monkeypatch: pytest.MonkeyPatch, fake_sessions: Sessions
) -> None:
    statuses = with_posts(monkeypatch, [summary(1), summary(2, "Add Two Numbers")])
    sink = FakeSink()
    assert notify_reviews(fake_sessions, sink, "local") == ("opened 2 review issue(s)",)
    assert [title for title, _ in sink.opened] == [issue_title(1), issue_title(2)]
    assert statuses == ["needs_review"]


def test_a_post_that_already_has_an_issue_is_left_alone(
    monkeypatch: pytest.MonkeyPatch, fake_sessions: Sessions
) -> None:
    with_posts(monkeypatch, [summary(1), summary(2)])
    sink = FakeSink({issue_title(1)})
    assert notify_reviews(fake_sessions, sink, "local") == ("opened 1 review issue(s)",)
    assert [title for title, _ in sink.opened] == [issue_title(2)]


def test_a_second_pass_opens_nothing(
    monkeypatch: pytest.MonkeyPatch, fake_sessions: Sessions
) -> None:
    with_posts(monkeypatch, [summary(1)])
    sink = FakeSink()
    notify_reviews(fake_sessions, sink, "local")
    assert notify_reviews(fake_sessions, sink, "local") == ()
    assert len(sink.opened) == 1


def test_nothing_to_review_says_nothing(
    monkeypatch: pytest.MonkeyPatch, fake_sessions: Sessions
) -> None:
    with_posts(monkeypatch, [])
    assert notify_reviews(fake_sessions, FakeSink(), "local") == ()


def test_the_issue_mentions_the_owner_and_holds_only_public_facts(
    monkeypatch: pytest.MonkeyPatch, fake_sessions: Sessions
) -> None:
    with_posts(monkeypatch, [summary(7, "Two\nSum")])
    sink = FakeSink()
    notify_reviews(fake_sessions, sink, "local", mention="ShyneChikwapulo")
    body = sink.opened[0][1]
    assert body.startswith("@ShyneChikwapulo")
    assert "Post 7, Two Sum, needs a human look" in body
