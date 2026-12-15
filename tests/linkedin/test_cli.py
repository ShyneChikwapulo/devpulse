from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from devpulse.linkedin.cli import main

NOW = datetime(2026, 12, 16, 10, 0, tzinfo=UTC)
ACCESS = "access-token-value-abc_def"


@pytest.fixture(autouse=True)
def clean(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    for name in ("CLIENT_ID", "CLIENT_SECRET", "ACCESS_TOKEN", "MEMBER_ID"):
        monkeypatch.delenv(f"DEVPULSE_LINKEDIN_{name}", raising=False)


def handler(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/oauth/v2/accessToken":
        return httpx.Response(200, json={"access_token": ACCESS, "expires_in": 5184000})
    return httpx.Response(200, json={"sub": "member-123"})


def test_login_needs_the_client_id_and_secret(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["login"], now=NOW) == 2
    assert "DEVPULSE_LINKEDIN_CLIENT_ID" in capsys.readouterr().err


def test_login_saves_the_token_and_shows_none_of_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DEVPULSE_LINKEDIN_CLIENT_ID", "client-1")
    monkeypatch.setenv("DEVPULSE_LINKEDIN_CLIENT_SECRET", "client-secret-value-xyz_123")
    path = tmp_path / "saved.env"
    code = main(
        ["login", "--env-file", str(path)],
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        now=NOW,
        get_code=lambda url, state: "code-1",
        ignored=lambda target: True,
    )
    out = capsys.readouterr()
    assert code == 0
    assert ACCESS not in out.out + out.err
    assert f"DEVPULSE_LINKEDIN_ACCESS_TOKEN={ACCESS}" in path.read_text(encoding="utf-8")


def test_a_failed_sign_in_exits_with_one_and_saves_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DEVPULSE_LINKEDIN_CLIENT_ID", "client-1")
    monkeypatch.setenv("DEVPULSE_LINKEDIN_CLIENT_SECRET", "client-secret-value-xyz_123")
    path = tmp_path / "saved.env"
    code = main(
        ["login", "--env-file", str(path)],
        now=NOW,
        get_code=lambda url, state: "code-1",
        ignored=lambda target: False,
    )
    assert code == 1
    assert "not ignored by git" in capsys.readouterr().err
    assert not path.exists()


def check_handler(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"sub": "member-123"})


def test_check_needs_a_token_and_a_member_id(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["check"], now=NOW) == 2
    assert "DEVPULSE_LINKEDIN_ACCESS_TOKEN" in capsys.readouterr().err


def test_check_confirms_the_token_without_posting(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DEVPULSE_LINKEDIN_ACCESS_TOKEN", ACCESS)
    monkeypatch.setenv("DEVPULSE_LINKEDIN_MEMBER_ID", "member-123")
    client = httpx.Client(transport=httpx.MockTransport(check_handler))
    code = main(["check"], http_client=client, now=NOW)
    out = capsys.readouterr().out
    assert code == 0
    assert "belongs to the configured member" in out
    assert "nothing was posted" in out
    assert ACCESS not in out
