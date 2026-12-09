import httpx
import pytest

from devpulse.publish.cli import main
from tests.publish.fake_github import NAME, OWNER, TOKEN, FakeGitHub


def client_for(fake: FakeGitHub) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(fake))


@pytest.fixture
def portfolio(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DEVPULSE_PORTFOLIO_REPOSITORY", f"{OWNER}/{NAME}")
    monkeypatch.setenv("DEVPULSE_PORTFOLIO_TOKEN", TOKEN)


def test_check_reports_each_thing_that_works(
    portfolio: None, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeGitHub()
    assert main(["check"], http_client=client_for(fake)) == 0
    out = capsys.readouterr().out
    assert "is reachable (private)" in out
    assert "pull requests can be read" in out
    assert "writing was not tested" in out
    assert TOKEN not in out


def test_check_with_write_leaves_no_branch_behind(
    portfolio: None, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = FakeGitHub()
    assert main(["check", "--write"], http_client=client_for(fake)) == 0
    assert "contents can be written" in capsys.readouterr().out
    assert list(fake.refs) == ["main"]


def test_check_with_a_wrong_token_is_an_error_without_the_token(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DEVPULSE_PORTFOLIO_REPOSITORY", f"{OWNER}/{NAME}")
    monkeypatch.setenv("DEVPULSE_PORTFOLIO_TOKEN", "wrong-token-value")
    assert main(["check"], http_client=client_for(FakeGitHub())) == 1
    err = capsys.readouterr().err
    assert "error: GitHub returned 401" in err
    assert "wrong-token-value" not in err


def test_check_without_settings_says_which_are_missing(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["check"]) == 2
    assert "DEVPULSE_PORTFOLIO_TOKEN" in capsys.readouterr().err


def test_files_without_a_database_says_so(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["files", "1"]) == 2
    assert "DEVPULSE_DATABASE_URL" in capsys.readouterr().err


def test_a_bad_timezone_is_a_configuration_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DEVPULSE_TIMEZONE", "Nowhere/Land")
    assert main(["check"]) == 2
    assert "not a known timezone" in capsys.readouterr().err
