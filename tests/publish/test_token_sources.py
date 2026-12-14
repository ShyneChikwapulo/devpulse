from collections.abc import Sequence
from pathlib import Path

import httpx
import pytest

from devpulse.publish.app_auth import GitHubAppToken
from devpulse.publish.auth import AuthConfigError, build_token_source
from devpulse.publish.errors import PublishRejected
from devpulse.publish.github import PortfolioRepository
from devpulse.publish.settings import PublishSettings
from devpulse.publish.tokens import StaticToken, TokenSource
from tests.publish.fake_github import NAME, OWNER, TOKEN, FakeGitHub

PEM = "-----BEGIN RSA PRIVATE KEY-----\nabc\n-----END RSA PRIVATE KEY-----\n"


class CountingSource:
    def __init__(self) -> None:
        self.calls = 0

    def token(self) -> str:
        self.calls += 1
        return TOKEN

    def secrets(self) -> Sequence[str]:
        return (TOKEN, "another-secret")

    def description(self) -> str:
        return "a counting source"


def repo_with(source: TokenSource, handler: httpx.MockTransport) -> PortfolioRepository:
    return PortfolioRepository(
        f"{OWNER}/{NAME}",
        source,
        client=httpx.Client(transport=handler),
    )


def test_the_client_asks_its_source_for_a_token_on_every_request() -> None:
    source = CountingSource()
    repo = repo_with(source, httpx.MockTransport(FakeGitHub()))
    repo.branch_head("main")
    repo.branch_head("main")
    assert source.calls == 2


def test_every_secret_of_a_source_is_removed_from_messages() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"message": f"bad {TOKEN} and another-secret"})

    repo = repo_with(CountingSource(), httpx.MockTransport(refuse))
    with pytest.raises(PublishRejected) as caught:
        repo.branch_head("main")
    text = str(caught.value)
    assert TOKEN not in text
    assert "another-secret" not in text
    assert "[token]" in text


def test_the_client_says_which_credentials_it_uses() -> None:
    plain = PortfolioRepository(f"{OWNER}/{NAME}", TOKEN)
    assert plain.credentials == "a personal access token"
    assert repo_with(CountingSource(), httpx.MockTransport(FakeGitHub())).credentials == (
        "a counting source"
    )


def settings_with(monkeypatch: pytest.MonkeyPatch, **values: str) -> PublishSettings:
    for name, value in values.items():
        monkeypatch.setenv(f"DEVPULSE_{name}", value)
    return PublishSettings()


def test_without_a_repository_there_are_no_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = settings_with(monkeypatch, PORTFOLIO_TOKEN="a-token")
    assert build_token_source(settings) is None


def test_a_repository_without_any_credential_gives_none(monkeypatch: pytest.MonkeyPatch) -> None:
    assert build_token_source(settings_with(monkeypatch, PORTFOLIO_REPOSITORY="o/n")) is None


def test_a_token_gives_a_static_source(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = settings_with(monkeypatch, PORTFOLIO_REPOSITORY="o/n", PORTFOLIO_TOKEN="a-token")
    source = build_token_source(settings)
    assert isinstance(source, StaticToken)
    assert source.token() == "a-token"


def test_the_app_wins_over_a_token(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = settings_with(
        monkeypatch,
        PORTFOLIO_REPOSITORY="o/n",
        PORTFOLIO_TOKEN="a-token",
        PORTFOLIO_APP_CLIENT_ID="Iv1",
        PORTFOLIO_APP_PRIVATE_KEY=PEM,
    )
    assert isinstance(build_token_source(settings), GitHubAppToken)


def test_the_private_key_can_come_from_a_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    key_file = tmp_path / "app.pem"
    key_file.write_text(PEM, encoding="utf-8")
    settings = settings_with(
        monkeypatch,
        PORTFOLIO_REPOSITORY="o/n",
        PORTFOLIO_APP_CLIENT_ID="Iv1",
        PORTFOLIO_APP_PRIVATE_KEY_FILE=str(key_file),
    )
    assert isinstance(build_token_source(settings), GitHubAppToken)


@pytest.mark.parametrize(
    "values",
    [
        {"PORTFOLIO_APP_CLIENT_ID": "Iv1"},
        {"PORTFOLIO_APP_PRIVATE_KEY": PEM},
    ],
)
def test_half_an_app_is_an_error_that_names_both_halves(
    monkeypatch: pytest.MonkeyPatch, values: dict[str, str]
) -> None:
    settings = settings_with(
        monkeypatch, PORTFOLIO_REPOSITORY="o/n", PORTFOLIO_TOKEN="a-token", **values
    )
    with pytest.raises(AuthConfigError, match="CLIENT_ID.*PRIVATE_KEY"):
        build_token_source(settings)


def test_a_key_file_that_is_missing_is_an_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    settings = settings_with(
        monkeypatch,
        PORTFOLIO_REPOSITORY="o/n",
        PORTFOLIO_APP_CLIENT_ID="Iv1",
        PORTFOLIO_APP_PRIVATE_KEY_FILE=str(tmp_path / "missing.pem"),
    )
    with pytest.raises(AuthConfigError, match="cannot read the app's private key file"):
        build_token_source(settings)


def test_a_key_that_is_not_pem_is_an_error_without_showing_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = settings_with(
        monkeypatch,
        PORTFOLIO_REPOSITORY="o/n",
        PORTFOLIO_APP_CLIENT_ID="Iv1",
        PORTFOLIO_APP_PRIVATE_KEY="secret-looking-text",
    )
    with pytest.raises(AuthConfigError, match="PEM text") as caught:
        build_token_source(settings)
    assert "secret-looking-text" not in str(caught.value)


def test_blank_app_settings_mean_not_set(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = settings_with(
        monkeypatch,
        PORTFOLIO_REPOSITORY="o/n",
        PORTFOLIO_TOKEN="a-token",
        PORTFOLIO_APP_CLIENT_ID="",
        PORTFOLIO_APP_PRIVATE_KEY="",
        PORTFOLIO_APP_PRIVATE_KEY_FILE="",
    )
    assert isinstance(build_token_source(settings), StaticToken)
