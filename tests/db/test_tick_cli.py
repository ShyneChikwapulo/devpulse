import logging
from collections.abc import Callable, Iterator
from pathlib import Path

import httpx
import pytest
from sqlalchemy.orm import Session, sessionmaker

from devpulse.tick.cli import main
from tests.db.env import isolate_worker_environment
from tests.db.publish_support import NOW, approved_post
from tests.db.review_support import analysed_post
from tests.publish import fake_github as gh
from tests.publish.fakes import FakeRasterizer

Sessions = sessionmaker[Session]


@pytest.fixture
def configured(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, database_url: str) -> None:
    isolate_worker_environment(monkeypatch, tmp_path, database_url)
    monkeypatch.setenv("DEVPULSE_PORTFOLIO_REPOSITORY", f"{gh.OWNER}/{gh.NAME}")
    monkeypatch.setenv("DEVPULSE_PORTFOLIO_TOKEN", gh.TOKEN)
    monkeypatch.setenv("DEVPULSE_TIMEZONE", "Africa/Johannesburg")
    monkeypatch.setenv("DEVPULSE_PUBLISH_AT", "10:00")


def run(handler: Callable[[httpx.Request], httpx.Response], *argv: str) -> int:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return main(list(argv), now=NOW, rasterizer=FakeRasterizer(), http_client=client)


def test_a_pass_after_the_slot_opens_the_pull_request(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    approved_post(sessions)
    fake = gh.FakeGitHub()
    assert run(fake, "--once") == 0
    assert "opened pull request #1 with 1 post(s)" in capsys.readouterr().out
    assert len(fake.pulls) == 1


def test_a_pass_before_the_slot_does_nothing(
    sessions: Sessions,
    configured: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("DEVPULSE_PUBLISH_AT", "23:00")
    approved_post(sessions)
    fake = gh.FakeGitHub()
    assert run(fake, "--once") == 0
    assert capsys.readouterr().out.strip() == "nothing to do"
    assert fake.pulls == []


def test_auto_approval_can_be_switched_on(
    sessions: Sessions,
    configured: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("DEVPULSE_AUTO_APPROVE", "true")
    post_id = analysed_post(sessions, owner_id="local")
    fake = gh.FakeGitHub()
    assert run(fake, "--once") == 0
    out = capsys.readouterr().out
    assert f"approved post(s) {post_id}" in out
    assert "opened pull request #1" in out


def test_without_portfolio_settings_it_still_runs(
    sessions: Sessions,
    configured: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("DEVPULSE_PORTFOLIO_TOKEN")
    approved_post(sessions)
    assert main(["--once"], now=NOW, rasterizer=FakeRasterizer()) == 0
    assert capsys.readouterr().out.strip() == "nothing to do"


def test_a_bad_publish_time_is_a_configuration_error(
    sessions: Sessions,
    configured: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("DEVPULSE_PUBLISH_AT", "soon")
    assert main(["--once"]) == 2
    assert "publish_at" in capsys.readouterr().err


def test_an_unknown_rasterizer_is_a_configuration_error(
    sessions: Sessions,
    configured: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("DEVPULSE_RASTERIZER", "nope")
    assert main(["--once"]) == 2
    assert "unknown rasterizer 'nope'" in capsys.readouterr().err


@pytest.fixture
def keep_log_formatters() -> Iterator[None]:
    root = logging.getLogger()
    saved = [(handler, handler.formatter) for handler in root.handlers]
    yield
    for handler, formatter in saved:
        handler.setFormatter(formatter)


def test_with_hidden_links_nothing_that_names_the_portfolio_is_printed(
    sessions: Sessions,
    configured: None,
    keep_log_formatters: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("DEVPULSE_HIDE_LINKS", "true")
    approved_post(sessions)
    assert run(gh.FakeGitHub(), "--once") == 0
    out = capsys.readouterr().out
    assert "opened pull request #1 with 1 post(s): [link hidden]" in out
    assert "github.com" not in out
    assert f"{gh.OWNER}/{gh.NAME}" not in out
