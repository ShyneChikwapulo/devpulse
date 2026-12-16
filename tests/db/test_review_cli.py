import json
from pathlib import Path

import pytest
from sqlalchemy.orm import Session, sessionmaker

from devpulse.analysis.service import Verdict
from devpulse.db.models import PostStatus
from devpulse.review.cli import main
from tests.analysis.golden import analysis
from tests.db.analysis_support import analysis_rows, get_post
from tests.db.env import isolate_worker_environment
from tests.db.review_support import analysed_post, palindrome_post

Sessions = sessionmaker[Session]
OWNER = "local"


@pytest.fixture
def configured(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, database_url: str) -> None:
    isolate_worker_environment(monkeypatch, tmp_path, database_url)


def run(*argv: str) -> int:
    return main(list(argv))


def test_the_list_shows_every_post_with_status_and_cost(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    analysed_post(sessions, owner_id=OWNER)
    palindrome_post(sessions, owner_id=OWNER)
    assert run("list") == 0
    out = capsys.readouterr().out
    assert "leetcode:0001:csharp" in out
    assert "ready" in out
    assert "Two Sum (O(n^2) time, O(1) space)" in out
    assert "leetcode:0009:csharp" in out
    assert "received" in out
    assert run("list", "--status", "ready") == 0
    assert "leetcode:0009:csharp" not in capsys.readouterr().out


def test_an_empty_list_says_so(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run("list") == 0
    assert capsys.readouterr().out.strip() == "no posts"


def test_show_prints_the_analysis_the_cited_code_and_the_numbered_listing(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    post_id = analysed_post(sessions, owner_id=OWNER)
    assert run("show", str(post_id)) == 0
    out = capsys.readouterr().out
    assert f"Post {post_id}  leetcode:0001:csharp  [ready]  revision 1" in out
    assert "1. Two Sum (Easy)  topics: Array, Hash Table" in out
    assert "by scripted / scripted-1" in out
    assert "Reasons: none" in out
    assert "Approach: Brute force with nested loops" in out
    assert "Time  O(n^2)  (cites lines: 4, 7)" in out
    assert "Space O(1)  (cites lines: 10, 14)" in out
    assert "for (int i = 0; i < nums.Length - 1; i++)" in out
    assert "Techniques: brute-force, array" in out
    assert "Caption (" in out
    assert "Code:" in out


def test_show_prints_the_reasons_of_a_post_that_needs_review(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    post_id = analysed_post(
        sessions, owner_id=OWNER, verdict=Verdict.NEEDS_REVIEW, reasons=("the caption is empty",)
    )
    assert run("show", str(post_id)) == 0
    out = capsys.readouterr().out
    assert "Reasons:" in out
    assert "- the caption is empty" in out


def test_show_json_prints_only_the_result(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    post_id = analysed_post(sessions, owner_id=OWNER)
    assert run("show", str(post_id), "--json") == 0
    data = json.loads(capsys.readouterr().out)
    assert data["time_complexity"]["big_o"] == "O(n^2)"
    assert data["approach_name"] == "Brute force with nested loops"


def test_a_missing_post_is_an_error(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run("show", "999") == 1
    assert "error: post 999 does not exist" in capsys.readouterr().err


def test_approving(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    post_id = analysed_post(sessions, owner_id=OWNER)
    assert run("approve", str(post_id)) == 0
    assert f"post {post_id} approved" in capsys.readouterr().out
    assert get_post(sessions, post_id).status == PostStatus.APPROVED


def test_a_post_that_needs_review_asks_for_the_flag(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    post_id = analysed_post(
        sessions, owner_id=OWNER, verdict=Verdict.NEEDS_REVIEW, reasons=("the caption is empty",)
    )
    assert run("approve", str(post_id)) == 1
    assert "--accept-reasons" in capsys.readouterr().err
    assert get_post(sessions, post_id).status == PostStatus.NEEDS_REVIEW
    assert run("approve", str(post_id), "--accept-reasons") == 0
    assert get_post(sessions, post_id).status == PostStatus.APPROVED


def test_skipping_and_reopening(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    post_id = analysed_post(sessions, owner_id=OWNER)
    assert run("skip", str(post_id)) == 0
    assert f"post {post_id} skipped" in capsys.readouterr().out
    assert run("reopen", str(post_id)) == 0
    assert f"post {post_id} reopened as needs_review" in capsys.readouterr().out
    assert run("reopen", str(post_id)) == 1
    assert "not skipped" in capsys.readouterr().err


def test_editing_the_caption_warns_about_the_rules_and_keeps_the_rest(
    sessions: Sessions, configured: None, capsys: pytest.CaptureFixture[str]
) -> None:
    post_id = analysed_post(sessions, owner_id=OWNER)
    assert run("edit", str(post_id), "--caption", "I solved this myself.") == 0
    out = capsys.readouterr().out
    assert f"post {post_id} edited and ready for approval" in out
    assert "warning: the caption does not end with a question" in out
    row = analysis_rows(sessions)[-1]
    assert row.provider == "human"
    assert row.result is not None
    assert row.result["caption"] == "I solved this myself."
    assert row.result["approach_name"] == "Brute force with nested loops"
    assert get_post(sessions, post_id).status == PostStatus.READY


def test_editing_from_a_file(
    sessions: Sessions, configured: None, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    post_id = analysed_post(sessions, owner_id=OWNER)
    path = tmp_path / "post.json"
    path.write_text(json.dumps(analysis(caption="A caption from a file.")), encoding="utf-8")
    assert run("edit", str(post_id), "--from-file", str(path)) == 0
    assert analysis_rows(sessions)[-1].result is not None
    assert analysis_rows(sessions)[-1].result["caption"] == "A caption from a file."  # type: ignore[index]
    assert run("edit", str(post_id), "--from-file", str(path), "--caption", "Both given.") == 0
    assert analysis_rows(sessions)[-1].result["caption"] == "Both given."  # type: ignore[index]


def test_a_bad_edit_is_reported_and_changes_nothing(
    sessions: Sessions, configured: None, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    post_id = analysed_post(sessions, owner_id=OWNER)
    assert run("edit", str(post_id)) == 1
    assert "give --caption, --from-file or both" in capsys.readouterr().err
    empty = tmp_path / "empty.json"
    empty.write_text("{}", encoding="utf-8")
    assert run("edit", str(post_id), "--from-file", str(empty)) == 1
    assert "is not a valid analysis" in capsys.readouterr().err
    assert run("edit", str(post_id), "--from-file", str(tmp_path / "missing.json")) == 1
    assert "cannot read" in capsys.readouterr().err
    assert len(analysis_rows(sessions)) == 1


def test_a_missing_database_setting_is_a_configuration_error(
    sessions: Sessions,
    configured: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("DEVPULSE_DATABASE_URL")
    assert run("list") == 2
    assert "DEVPULSE_DATABASE_URL" in capsys.readouterr().err
