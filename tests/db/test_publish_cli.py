from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy.orm import Session, sessionmaker

from devpulse.db.models import PostStatus
from devpulse.publish.cli import main
from tests.db.analysis_support import get_post
from tests.db.env import isolate_worker_environment
from tests.db.review_support import analysed_post, palindrome_post
from tests.publish.fakes import FakeRasterizer

Sessions = sessionmaker[Session]
WHEN = datetime(2026, 12, 9, 11, 8, 20, tzinfo=timezone(timedelta(hours=2)))


@pytest.fixture
def configured(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, database_url: str) -> None:
    isolate_worker_environment(monkeypatch, tmp_path, database_url)


def test_files_writes_the_markdown_and_the_images_in_the_portfolio_layout(
    sessions: Sessions,
    configured: None,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    post_id = analysed_post(sessions, owner_id="local")
    out = tmp_path / "preview"
    argv = ["files", str(post_id), "--out", str(out)]
    assert main(argv, now=WHEN, rasterizer=FakeRasterizer()) == 0
    markdown = out / "src/content/feed/2026-12-09-leetcode-0001-two-sum-csharp.md"
    image = out / "public/feed/leetcode-0001-two-sum-csharp-1.webp"
    text = markdown.read_text(encoding="utf-8")
    assert text.startswith('---\ndate: 2026-12-09T11:08:20+02:00\ntitle: "LeetCode 1: Two Sum"\n')
    assert image.read_bytes()[:4] == b"RIFF"
    printed = capsys.readouterr().out
    assert "This is a preview only" in printed
    assert "leetcode-0001-two-sum-csharp-1.webp" in printed
    assert get_post(sessions, post_id).status == PostStatus.READY


def test_files_for_a_post_without_an_analysis_is_an_error(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    post_id = palindrome_post(sessions, owner_id="local")
    assert main(["files", str(post_id)], now=WHEN, rasterizer=FakeRasterizer()) == 1
    assert "no analysis result to publish" in capsys.readouterr().err


def test_files_for_a_missing_post_is_an_error(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["files", "999"], now=WHEN, rasterizer=FakeRasterizer()) == 1
    assert "post 999 does not exist" in capsys.readouterr().err


def test_an_unknown_rasterizer_is_a_configuration_error(
    sessions: Sessions,
    configured: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    post_id = analysed_post(sessions, owner_id="local")
    monkeypatch.setenv("DEVPULSE_RASTERIZER", "nope")
    assert main(["files", str(post_id)], now=WHEN) == 2
    assert "unknown rasterizer 'nope'" in capsys.readouterr().err
