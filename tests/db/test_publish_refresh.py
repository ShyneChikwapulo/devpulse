import io
from pathlib import Path

import httpx
import pytest
from PIL import Image
from sqlalchemy.orm import Session, sessionmaker

from devpulse.publish.cli import main
from devpulse.publish.post_file import plan_paths
from devpulse.publish.store import list_publications
from tests.db.env import isolate_worker_environment
from tests.db.events import make_event
from tests.db.publish_support import NOW, OWNER, approved_post
from tests.publish import fake_github as gh
from tests.publish.fakes import FakeRasterizer

Sessions = sessionmaker[Session]
IMAGE = plan_paths(make_event(), NOW, 1).images[0]
SECOND_IMAGE = plan_paths(make_event(), NOW, 2).images[1]


def png(color: tuple[int, int, int]) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (2160, 2700), color).save(buffer, "PNG")
    return buffer.getvalue()


NEW_DESIGN = FakeRasterizer(content=png((10, 20, 30)))


@pytest.fixture
def configured(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, database_url: str) -> None:
    isolate_worker_environment(monkeypatch, tmp_path, database_url)
    monkeypatch.setenv("DEVPULSE_PORTFOLIO_REPOSITORY", f"{gh.OWNER}/{gh.NAME}")
    monkeypatch.setenv("DEVPULSE_PORTFOLIO_TOKEN", gh.TOKEN)
    monkeypatch.setenv("DEVPULSE_TIMEZONE", "Africa/Johannesburg")


def run(fake: gh.FakeGitHub, *argv: str, rasterizer: FakeRasterizer | None = None) -> int:
    client = httpx.Client(transport=httpx.MockTransport(fake))
    return main(list(argv), now=NOW, rasterizer=rasterizer or FakeRasterizer(), http_client=client)


def published(sessions: Sessions, fake: gh.FakeGitHub, *, into_main: bool = True) -> int:
    post_id = approved_post(sessions)
    assert run(fake, "publish") == 0
    fake.merge(1)
    if into_main:
        fake.refs[gh.BASE] = fake.refs[fake.pulls[0]["head"]["ref"]]
    assert run(fake, "sync") == 0
    return post_id


def test_cards_that_already_match_open_nothing(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = gh.FakeGitHub()
    published(sessions, fake)
    capsys.readouterr()
    assert run(fake, "refresh") == 0
    out = capsys.readouterr().out
    assert "0 card(s) of 0 post(s) differ from the portfolio, 1 already match" in out
    assert len(fake.pulls) == 1


def test_a_new_design_opens_one_pull_request_that_replaces_only_the_cards(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = gh.FakeGitHub()
    post_id = published(sessions, fake)
    capsys.readouterr()
    assert run(fake, "refresh", rasterizer=NEW_DESIGN) == 0
    out = capsys.readouterr().out
    assert "opened pull request #2 with 1 card(s) of 1 post(s)" in out
    assert "Two Sum" not in out
    branch = fake.pulls[1]["head"]["ref"]
    assert branch.startswith("devpulse/refresh-cards-")
    old = fake.branch_files(gh.BASE)
    new = fake.branch_files(branch)
    assert new[IMAGE] != old[IMAGE]
    assert {path: data for path, data in new.items() if path != IMAGE} == {
        path: data for path, data in old.items() if path != IMAGE
    }
    assert fake.branch_messages(branch)[0] == "tune(feed): redraw the cards of LeetCode 1 Two Sum"
    assert f"post {post_id}: Two Sum" in fake.pulls[1]["body"]
    with sessions() as session:
        assert len(list_publications(session, OWNER)) == 1


def test_a_dry_run_shows_what_would_change_and_opens_nothing(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = gh.FakeGitHub()
    post_id = published(sessions, fake)
    capsys.readouterr()
    assert run(fake, "refresh", "--dry-run", rasterizer=NEW_DESIGN) == 0
    out = capsys.readouterr().out
    assert "1 card(s) of 1 post(s) differ" in out
    assert f"would redraw post {post_id}" in out
    assert "dry run: nothing was opened" in out
    assert len(fake.pulls) == 1


def test_asking_again_returns_the_same_pull_request(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = gh.FakeGitHub()
    published(sessions, fake)
    assert run(fake, "refresh", rasterizer=NEW_DESIGN) == 0
    capsys.readouterr()
    assert run(fake, "refresh", rasterizer=NEW_DESIGN) == 0
    out = capsys.readouterr().out
    assert "pull request #2 already exists for these cards and is open" in out
    assert len(fake.pulls) == 2


def test_only_the_chosen_post_is_refreshed(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = gh.FakeGitHub()
    published(sessions, fake)
    capsys.readouterr()
    assert run(fake, "refresh", "--post", "999", rasterizer=NEW_DESIGN) == 0
    assert "0 card(s) of 0 post(s) differ" in capsys.readouterr().out
    assert len(fake.pulls) == 1


def test_a_post_whose_cards_are_not_in_the_portfolio_yet_is_left_out(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = gh.FakeGitHub()
    post_id = published(sessions, fake, into_main=False)
    capsys.readouterr()
    assert run(fake, "refresh", rasterizer=NEW_DESIGN) == 0
    out = capsys.readouterr().out
    assert f"post {post_id} left out: its cards are not all in the portfolio" in out
    assert len(fake.pulls) == 1


def test_a_post_with_more_cards_in_the_portfolio_than_now_is_left_out(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = gh.FakeGitHub({SECOND_IMAGE: b"an old second card"})
    post_id = published(sessions, fake)
    capsys.readouterr()
    assert run(fake, "refresh", rasterizer=NEW_DESIGN) == 0
    out = capsys.readouterr().out
    assert f"post {post_id} left out: the portfolio holds more cards" in out
    assert len(fake.pulls) == 1


def test_with_no_published_posts_it_says_so(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(gh.FakeGitHub(), "refresh") == 0
    assert "no published posts to refresh" in capsys.readouterr().out
