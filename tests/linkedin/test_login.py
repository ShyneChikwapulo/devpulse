import subprocess
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qs, parse_qsl, urlsplit

import httpx
import pytest

from devpulse.linkedin.login import (
    REDIRECT_URI,
    LoginError,
    authorization_url,
    code_from_redirect,
    exchange_code,
    fetch_member_id,
    git_ignores,
    serve_for_code,
    sign_in,
    update_env_file,
)

NOW = datetime(2026, 12, 16, 10, 0, tzinfo=UTC)
ACCESS = "access-token-value-abc_def"
CLIENT_SECRET = "client-secret-value-xyz_123"
Handler = Callable[[httpx.Request], httpx.Response]


def client(handler: Handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def linkedin(forms: list[dict[str, str]], auth: list[str]) -> Handler:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/oauth/v2/accessToken":
            forms.append(dict(parse_qsl(request.content.decode())))
            body = {"access_token": ACCESS, "expires_in": 5184000, "scope": "openid"}
            return httpx.Response(200, json=body)
        auth.append(request.headers["authorization"])
        return httpx.Response(200, json={"sub": "member-123", "name": "Someone"})

    return handle


def test_the_authorization_address_carries_the_scopes_and_the_state() -> None:
    url = authorization_url("client-1", "state-1")
    query = parse_qs(urlsplit(url).query)
    assert url.startswith("https://www.linkedin.com/oauth/v2/authorization?")
    assert query["response_type"] == ["code"]
    assert query["client_id"] == ["client-1"]
    assert query["redirect_uri"] == [REDIRECT_URI]
    assert query["state"] == ["state-1"]
    assert query["scope"] == ["openid profile w_member_social"]
    assert "scope=openid%20profile%20w_member_social" in url


def test_the_code_is_read_from_the_address_the_browser_ended_on() -> None:
    address = "http://localhost:8765/callback?code=abc&state=s1"
    assert code_from_redirect(address, "s1") == "abc"
    assert code_from_redirect("  code=abc&state=s1  ", "s1") == "abc"


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        ("http://localhost:8765/callback?code=abc&state=other", "state"),
        ("http://localhost:8765/callback?error=access_denied&state=s1", "access_denied"),
        ("http://localhost:8765/callback?state=s1", "no code"),
        ("", "state"),
    ],
)
def test_a_bad_answer_is_refused(answer: str, message: str) -> None:
    with pytest.raises(LoginError, match=message):
        code_from_redirect(answer, "s1")


def test_the_local_server_hands_back_the_code() -> None:
    def call(port: int) -> None:
        def go() -> None:
            httpx.get(f"http://127.0.0.1:{port}/favicon.ico")
            httpx.get(f"http://127.0.0.1:{port}/callback", params={"code": "abc", "state": "s1"})

        threading.Thread(target=go, daemon=True).start()

    assert serve_for_code("s1", port=0, timeout=10.0, ready=call) == "abc"


def test_the_local_server_ignores_an_answer_with_the_wrong_state() -> None:
    def call(port: int) -> None:
        def go() -> None:
            httpx.get(f"http://127.0.0.1:{port}/callback", params={"code": "abc", "state": "x"})

        threading.Thread(target=go, daemon=True).start()

    with pytest.raises(LoginError, match="state"):
        serve_for_code("s1", port=0, timeout=10.0, ready=call)


def test_the_local_server_gives_up_after_the_timeout() -> None:
    with pytest.raises(LoginError, match="in time"):
        serve_for_code("s1", port=0, timeout=0.3)


def test_the_code_is_traded_for_a_token() -> None:
    forms: list[dict[str, str]] = []
    grant = exchange_code(client(linkedin(forms, [])), "client-1", CLIENT_SECRET, "code-1")
    assert (grant.access_token, grant.expires_in) == (ACCESS, 5184000)
    assert forms == [
        {
            "grant_type": "authorization_code",
            "code": "code-1",
            "client_id": "client-1",
            "client_secret": CLIENT_SECRET,
            "redirect_uri": REDIRECT_URI,
        }
    ]


def test_a_refused_trade_never_shows_the_secret_or_the_code() -> None:
    text = "x" * 290 + CLIENT_SECRET + " code-1"

    def refuse(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, text=text)

    with pytest.raises(LoginError) as caught:
        exchange_code(client(refuse), "client-1", CLIENT_SECRET, "code-1")
    message = str(caught.value)
    assert CLIENT_SECRET[:8] not in message
    assert "code-1" not in message
    assert "400" in message


def test_an_answer_without_a_token_is_an_error() -> None:
    def odd(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"scope": "openid"})

    with pytest.raises(LoginError, match="no access token"):
        exchange_code(client(odd), "client-1", CLIENT_SECRET, "code-1")


def test_a_network_failure_is_an_error_without_details() -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("slow")

    with pytest.raises(LoginError, match="ConnectTimeout"):
        exchange_code(client(down), "client-1", CLIENT_SECRET, "code-1")


def test_the_member_id_is_the_sub_of_the_userinfo_answer() -> None:
    auth: list[str] = []
    assert fetch_member_id(client(linkedin([], auth)), ACCESS) == "member-123"
    assert auth == [f"Bearer {ACCESS}"]


def test_a_refused_userinfo_call_is_an_error_without_the_token() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text=f"bad token {ACCESS}")

    with pytest.raises(LoginError) as caught:
        fetch_member_id(client(refuse), ACCESS)
    assert ACCESS not in str(caught.value)


def test_a_userinfo_answer_without_a_sub_is_an_error() -> None:
    def odd(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"name": "Someone"})

    with pytest.raises(LoginError, match="no member id"):
        fetch_member_id(client(odd), ACCESS)


def test_the_env_file_keeps_other_lines_and_replaces_or_adds_the_keys(tmp_path: Path) -> None:
    path = tmp_path / ".env"
    path.write_text(
        "# keep\nDEVPULSE_DATABASE_URL=x\nDEVPULSE_LINKEDIN_ACCESS_TOKEN=old\n"
        "# DEVPULSE_LINKEDIN_MEMBER_ID=\n",
        encoding="utf-8",
    )
    update_env_file(
        path,
        {"DEVPULSE_LINKEDIN_ACCESS_TOKEN": "new-value", "DEVPULSE_LINKEDIN_MEMBER_ID": "member-1"},
    )
    assert path.read_text(encoding="utf-8") == (
        "# keep\nDEVPULSE_DATABASE_URL=x\nDEVPULSE_LINKEDIN_ACCESS_TOKEN=new-value\n"
        "# DEVPULSE_LINKEDIN_MEMBER_ID=\nDEVPULSE_LINKEDIN_MEMBER_ID=member-1\n"
    )
    assert path.stat().st_mode & 0o777 == 0o600


def test_a_new_env_file_is_created_for_the_owner_only(tmp_path: Path) -> None:
    path = tmp_path / ".env"
    update_env_file(path, {"A": "1"})
    assert path.read_text(encoding="utf-8") == "A=1\n"
    assert path.stat().st_mode & 0o777 == 0o600


def test_a_file_without_a_final_newline_gets_its_new_line_on_a_new_row(tmp_path: Path) -> None:
    path = tmp_path / ".env"
    path.write_text("B=2", encoding="utf-8")
    update_env_file(path, {"A": "1"})
    assert path.read_text(encoding="utf-8") == "B=2\nA=1\n"


def test_git_ignores_tells_an_ignored_file_from_one_that_is_not(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / ".gitignore").write_text(".env\n", encoding="utf-8")
    assert git_ignores(tmp_path / ".env")
    assert not git_ignores(tmp_path / "other.txt")


def test_signing_in_saves_the_token_and_prints_none_of_it(tmp_path: Path) -> None:
    forms: list[dict[str, str]] = []
    asked: list[str] = []

    def get_code(url: str, state: str) -> str:
        asked.append(state)
        return "code-1"

    path = tmp_path / ".env"
    lines = sign_in(
        client_id="client-1",
        client_secret=CLIENT_SECRET,
        env_path=path,
        get_code=get_code,
        http=client(linkedin(forms, [])),
        now=NOW,
        ignored=lambda target: True,
    )
    saved = path.read_text(encoding="utf-8")
    assert f"DEVPULSE_LINKEDIN_ACCESS_TOKEN={ACCESS}\n" in saved
    assert "DEVPULSE_LINKEDIN_MEMBER_ID=member-123\n" in saved
    assert "DEVPULSE_LINKEDIN_TOKEN_EXPIRES=2027-02-13\n" in saved
    assert path.stat().st_mode & 0o777 == 0o600
    assert forms[0]["code"] == "code-1"
    assert len(asked) == 1
    joined = " ".join(lines)
    assert ACCESS not in joined
    assert CLIENT_SECRET not in joined
    assert "2027-02-13" in joined


def test_nothing_is_asked_or_saved_when_the_env_file_is_not_ignored(tmp_path: Path) -> None:
    def get_code(url: str, state: str) -> str:
        raise AssertionError("the browser step must not start")

    path = tmp_path / ".env"
    with pytest.raises(LoginError, match="not ignored by git"):
        sign_in(
            client_id="client-1",
            client_secret=CLIENT_SECRET,
            env_path=path,
            get_code=get_code,
            http=client(linkedin([], [])),
            now=NOW,
            ignored=lambda target: False,
        )
    assert not path.exists()
