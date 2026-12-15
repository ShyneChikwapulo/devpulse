from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import httpx
import pytest
from sqlalchemy.orm import Session, sessionmaker

from devpulse.tick.cli import main
from devpulse.tick.runner import run_tick
from tests.analysis.fakes import ScriptedProvider
from tests.db.env import isolate_worker_environment
from tests.db.publish_support import NOW
from tests.db.test_linkedin_store import publish
from tests.db.test_tick import config, make_worker
from tests.publish.fakes import FakeRasterizer

Sessions = sessionmaker[Session]
TOKEN = "tok-secret-value-1234567890"
UPLOAD_URL = "https://www.linkedin.com/dms-uploads/abc/uploaded-image/0?ca=x&ut=upload-secret"


@pytest.fixture
def configured(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, database_url: str) -> None:
    isolate_worker_environment(monkeypatch, tmp_path, database_url)
    monkeypatch.setenv("DEVPULSE_TIMEZONE", "Africa/Johannesburg")
    monkeypatch.setenv("DEVPULSE_PUBLISH_AT", "23:00")
    monkeypatch.setenv("DEVPULSE_LINKEDIN_ACCESS_TOKEN", TOKEN)
    monkeypatch.setenv("DEVPULSE_LINKEDIN_MEMBER_ID", "member-1")
    monkeypatch.setenv("DEVPULSE_LINKEDIN_FROM", "2000-01-01")
    monkeypatch.setenv("DEVPULSE_LINKEDIN_LINK_URL", "https://site.example.invalid/feed")


def linkedin_handler(seen: list[httpx.Request]) -> Callable[[httpx.Request], httpx.Response]:
    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.method == "PUT":
            return httpx.Response(201)
        if request.url.path == "/rest/images":
            value = {"uploadUrl": UPLOAD_URL, "image": "urn:li:image:C4E1"}
            return httpx.Response(200, json={"value": value})
        return httpx.Response(201, headers={"x-restli-id": "urn:li:share:7"})

    return handle


def run(seen: list[httpx.Request], *argv: str) -> int:
    client = httpx.Client(transport=httpx.MockTransport(linkedin_handler(seen)))
    return main(list(argv), now=NOW, rasterizer=FakeRasterizer(), linkedin_http_client=client)


def test_a_merged_post_is_sent_to_linkedin_by_the_tick(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    post_id = publish(sessions, number=1, slug="two-sum")
    seen: list[httpx.Request] = []
    assert run(seen, "--once") == 0
    out = capsys.readouterr().out
    assert f"LinkedIn: post {post_id} was posted" in out
    assert TOKEN not in out
    assert seen[-1].url.path == "/rest/posts"
    assert main(["--once"], now=NOW, rasterizer=FakeRasterizer()) == 0


def test_an_expired_token_sends_nothing_and_says_so(
    sessions: Sessions,
    configured: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("DEVPULSE_LINKEDIN_TOKEN_EXPIRES", "2020-01-01")
    publish(sessions, number=1, slug="two-sum")
    seen: list[httpx.Request] = []
    assert run(seen, "--once") == 0
    assert "expired on 2020-01-01" in capsys.readouterr().out
    assert seen == []


def test_a_token_without_a_member_id_is_a_configuration_error(
    sessions: Sessions,
    configured: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("DEVPULSE_LINKEDIN_MEMBER_ID")
    assert main(["--once"], now=NOW) == 2
    assert "DEVPULSE_LINKEDIN_MEMBER_ID" in capsys.readouterr().err


def test_a_token_without_a_start_date_is_a_configuration_error(
    sessions: Sessions,
    configured: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("DEVPULSE_LINKEDIN_FROM")
    assert main(["--once"], now=NOW) == 2
    assert "DEVPULSE_LINKEDIN_FROM" in capsys.readouterr().err


def test_a_failing_linkedin_stage_is_reported_and_does_not_stop_the_tick(
    sessions: Sessions, fixtures_dir: Path
) -> None:
    def boom(moment: datetime) -> tuple[str, ...]:
        raise RuntimeError("boom")

    worker = make_worker(sessions, fixtures_dir, ScriptedProvider([]))
    lines = run_tick(
        worker,
        sessions,
        config(),
        repository=None,
        rasterizer=FakeRasterizer(),
        now=NOW,
        linkedin=boom,
    )
    assert "posting to LinkedIn failed: RuntimeError: boom" in lines
