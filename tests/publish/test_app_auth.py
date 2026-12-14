import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from devpulse.publish.app_auth import GitHubAppToken
from devpulse.publish.errors import PublishRateLimited, PublishRejected, PublishUnavailable

CLIENT_ID = "Iv23liExampleClientId"
PEM_LABEL = "PRIVATE " + "KEY"
PEM_HEADER = f"-----BEGIN {PEM_LABEL}-----"
BROKEN_KEY = f"{PEM_HEADER}\nnot-a-real-key\n-----END {PEM_LABEL}-----\n"
REPOSITORY = "owner/portfolio"
INSTALLATION = 4242
START = 1_900_000_000.0
LOOKUP = f"/repos/{REPOSITORY}/installation"
MINT = f"/app/installations/{INSTALLATION}/access_tokens"
Handler = Callable[[httpx.Request], httpx.Response]


class Clock:
    def __init__(self, now: float = START) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


@pytest.fixture(scope="module")
def keys() -> tuple[str, str]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    public = (
        key.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode()
    )
    return private, public


class FakeApp:
    """The two GitHub calls a GitHub App makes, with real signature checks on its JWTs."""

    def __init__(self, public_key: str, clock: Clock, *, expires_in: float = 3600.0) -> None:
        self.public_key = public_key
        self.clock = clock
        self.expires_in = expires_in
        self.requests: list[tuple[str, str]] = []
        self.lookups = 0
        self.minted = 0
        self.claims: dict[str, Any] = {}
        self.header: dict[str, Any] = {}
        self.body: dict[str, Any] = {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append((request.method, request.url.path))
        auth = request.headers.get("authorization", "")
        if not auth.startswith("Bearer "):
            return httpx.Response(401, json={"message": "Requires authentication"})
        signed = auth.removeprefix("Bearer ")
        try:
            self.claims = jwt.decode(
                signed,
                self.public_key,
                algorithms=["RS256"],
                options={"verify_exp": False, "verify_iat": False, "verify_iss": False},
            )
        except jwt.PyJWTError:
            return httpx.Response(401, json={"message": "A JSON web token could not be decoded"})
        self.header = jwt.get_unverified_header(signed)
        if request.method == "GET" and request.url.path == LOOKUP:
            self.lookups += 1
            return httpx.Response(200, json={"id": INSTALLATION})
        if request.method == "POST" and request.url.path == MINT:
            self.minted += 1
            self.body = json.loads(request.content)
            expiry = datetime.fromtimestamp(self.clock() + self.expires_in, UTC)
            stamp = expiry.strftime("%Y-%m-%dT%H:%M:%SZ")
            return httpx.Response(
                201, json={"token": f"ghs_fake_token_{self.minted}", "expires_at": stamp}
            )
        return httpx.Response(404, json={"message": "Not Found"})


def source_for(
    handler: Handler, private: str, clock: Clock | None = None, **kwargs: Any
) -> GitHubAppToken:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return GitHubAppToken(
        CLIENT_ID, private, REPOSITORY, client=client, clock=clock or Clock(), **kwargs
    )


def canned(status: int, body: object = None, headers: dict[str, str] | None = None) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json=body or {"message": "x"}, headers=headers)

    return handler


def test_the_first_token_looks_up_the_installation_and_mints_a_token(
    keys: tuple[str, str],
) -> None:
    private, public = keys
    clock = Clock()
    fake = FakeApp(public, clock)
    assert source_for(fake, private, clock).token() == "ghs_fake_token_1"
    assert fake.requests == [("GET", LOOKUP), ("POST", MINT)]


def test_the_jwt_is_signed_with_rs256_and_has_the_claims_github_asks_for(
    keys: tuple[str, str],
) -> None:
    private, public = keys
    clock = Clock()
    fake = FakeApp(public, clock)
    source_for(fake, private, clock).token()
    assert fake.header["alg"] == "RS256"
    assert fake.claims["iss"] == CLIENT_ID
    assert fake.claims["iat"] == int(START) - 60
    assert fake.claims["exp"] == int(START) + 540
    assert fake.claims["exp"] - fake.claims["iat"] <= 600 + 60


def test_the_token_is_limited_to_the_repository_and_two_permissions(
    keys: tuple[str, str],
) -> None:
    private, public = keys
    clock = Clock()
    fake = FakeApp(public, clock)
    source_for(fake, private, clock).token()
    assert fake.body == {
        "repositories": ["portfolio"],
        "permissions": {"contents": "write", "pull_requests": "write"},
    }


def test_the_token_is_kept_until_shortly_before_it_expires(keys: tuple[str, str]) -> None:
    private, public = keys
    clock = Clock()
    fake = FakeApp(public, clock)
    source = source_for(fake, private, clock)
    first = source.token()
    clock.now += 3600 - 400
    assert source.token() == first
    assert fake.minted == 1


def test_it_is_renewed_inside_the_margin_without_looking_up_the_installation_again(
    keys: tuple[str, str],
) -> None:
    private, public = keys
    clock = Clock()
    fake = FakeApp(public, clock)
    source = source_for(fake, private, clock)
    first = source.token()
    clock.now += 3600 - 200
    second = source.token()
    assert (first, second) == ("ghs_fake_token_1", "ghs_fake_token_2")
    assert (fake.lookups, fake.minted) == (1, 2)


def test_every_token_and_jwt_that_was_made_is_a_secret(keys: tuple[str, str]) -> None:
    private, public = keys
    clock = Clock()
    source = source_for(FakeApp(public, clock), private, clock)
    assert source.secrets() == ()
    token = source.token()
    secrets = source.secrets()
    assert token in secrets
    assert any(item.count(".") == 2 for item in secrets)
    assert private not in secrets


def test_it_describes_itself_with_the_installation_once_it_is_known(
    keys: tuple[str, str],
) -> None:
    private, public = keys
    clock = Clock()
    source = source_for(FakeApp(public, clock), private, clock)
    assert source.description() == "a GitHub App"
    source.token()
    assert source.description() == "a GitHub App (installation 4242)"


def test_a_signature_that_github_would_refuse_is_refused_by_the_fake_too(
    keys: tuple[str, str],
) -> None:
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    _, public = keys
    clock = Clock()
    fake = FakeApp(public, clock)
    with pytest.raises(PublishRejected, match="client id.*key.*clock"):
        source_for(fake, other.decode(), clock).token()


@pytest.mark.parametrize(
    ("status", "kind", "fragment"),
    [
        (401, PublishRejected, "client id"),
        (404, PublishRejected, "not be installed"),
        (403, PublishRejected, "403"),
        (500, PublishUnavailable, "500"),
        (408, PublishUnavailable, "408"),
    ],
)
def test_failures_become_the_right_kind_of_error(
    keys: tuple[str, str], status: int, kind: type[Exception], fragment: str
) -> None:
    with pytest.raises(kind, match=fragment):
        source_for(canned(status), keys[0]).token()


def test_a_rate_limit_carries_the_wait(keys: tuple[str, str]) -> None:
    handler = canned(403, {"message": "API rate limit exceeded"}, {"retry-after": "30"})
    with pytest.raises(PublishRateLimited) as caught:
        source_for(handler, keys[0]).token()
    assert caught.value.retry_after_seconds == 30.0
    reset = canned(429, headers={"x-ratelimit-reset": str(int(START) + 90)})
    with pytest.raises(PublishRateLimited) as later:
        source_for(reset, keys[0]).token()
    assert later.value.retry_after_seconds == 90.0


def test_a_request_for_permissions_the_app_does_not_have_is_explained(
    keys: tuple[str, str],
) -> None:
    def refuse_the_token(request: httpx.Request) -> httpx.Response:
        if request.url.path == LOOKUP:
            return httpx.Response(200, json={"id": INSTALLATION})
        return httpx.Response(
            422, json={"message": "The permissions requested are not granted to this installation."}
        )

    with pytest.raises(PublishRejected, match="422: The permissions requested"):
        source_for(refuse_the_token, keys[0]).token()


def test_a_token_that_github_echoes_back_is_removed_from_the_message(
    keys: tuple[str, str],
) -> None:
    seen: list[str] = []

    def echo(request: httpx.Request) -> httpx.Response:
        header = request.headers["authorization"]
        seen.append(header.removeprefix("Bearer "))
        return httpx.Response(401, json={"message": f"rejected {header}"})

    with pytest.raises(PublishRejected) as caught:
        source_for(echo, keys[0]).token()
    assert seen[0] not in str(caught.value)
    assert "[token]" in str(caught.value)


def test_network_trouble_is_worth_trying_again_and_shows_nothing_secret(
    keys: tuple[str, str],
) -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timed out")

    with pytest.raises(PublishUnavailable, match="ConnectTimeout"):
        source_for(down, keys[0]).token()


def test_answers_that_are_not_what_github_documents_are_errors(keys: tuple[str, str]) -> None:
    private = keys[0]

    def lookup_then(mint: httpx.Response) -> Handler:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == LOOKUP:
                return httpx.Response(200, json={"id": INSTALLATION})
            return mint

        return handler

    with pytest.raises(PublishUnavailable, match="not JSON"):
        source_for(lookup_then(httpx.Response(201, text="<html>")), private).token()
    with pytest.raises(PublishUnavailable, match="did not return an installation token"):
        source_for(lookup_then(httpx.Response(201, json={"token": ""})), private).token()
    bad_expiry = httpx.Response(201, json={"token": "ghs_x", "expires_at": "someday"})
    with pytest.raises(PublishUnavailable, match="unreadable token expiry"):
        source_for(lookup_then(bad_expiry), private).token()
    with pytest.raises(PublishUnavailable, match="unexpected installation"):
        source_for(canned(200, {"unrelated": 1}), private).token()


def test_a_key_that_cannot_sign_is_rejected_without_showing_it(keys: tuple[str, str]) -> None:
    broken = BROKEN_KEY
    with pytest.raises(PublishRejected, match="could not sign a token") as caught:
        source_for(canned(200), broken).token()
    assert "not-a-real-key" not in str(caught.value)


@pytest.mark.parametrize(
    ("client_id", "key", "repository", "fragment"),
    [
        ("", PEM_HEADER, "owner/name", "client id"),
        ("Iv1", "just some text", "owner/name", "PEM text"),
        ("Iv1", PEM_HEADER, "not a repo", "owner/name"),
    ],
)
def test_the_inputs_are_checked(client_id: str, key: str, repository: str, fragment: str) -> None:
    with pytest.raises(ValueError, match=fragment):
        GitHubAppToken(client_id, key, repository)


def test_the_module_does_not_read_files_or_the_environment() -> None:
    source = (Path(__file__).parents[2] / "src/devpulse/publish/app_auth.py").read_text()
    assert "open(" not in source
    assert "environ" not in source
