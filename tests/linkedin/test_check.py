import json
from collections.abc import Callable
from datetime import date

import httpx
import pytest

from devpulse.linkedin.check import TEST_TEXT, run_check
from devpulse.linkedin.client import LinkedInClient, escape_text

TOKEN = "access-token-value-abc_def"
UPLOAD_URL = "https://www.linkedin.com/dms-uploads/abc/uploaded-image/0?ca=x&ut=upload-secret"
TODAY = date(2026, 12, 16)
Handler = Callable[[httpx.Request], httpx.Response]


def routed(
    seen: list[tuple[str, str]],
    bodies: list[dict[str, object]],
    *,
    sub: str = "member-1",
    with_id: bool = True,
) -> Handler:
    def handle(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path))
        if request.url.path == "/v2/userinfo":
            return httpx.Response(200, json={"sub": sub})
        if request.url.path == "/rest/images":
            value = {"uploadUrl": UPLOAD_URL, "image": "urn:li:image:C4E1"}
            return httpx.Response(200, json={"value": value})
        if request.method == "PUT":
            return httpx.Response(201)
        if request.method == "POST":
            bodies.append(json.loads(request.content))
            headers = {"x-restli-id": "urn:li:share:99"} if with_id else {}
            return httpx.Response(201, headers=headers)
        return httpx.Response(204)

    return handle


class Run:
    def __init__(
        self,
        *,
        sub: str = "member-1",
        with_id: bool = True,
        expires: date | None = None,
        write: bool = False,
        public: bool = False,
        images: int = 1,
        wait: Callable[[str], str] | None = None,
    ) -> None:
        self.seen: list[tuple[str, str]] = []
        self.bodies: list[dict[str, object]] = []
        self.said: list[str] = []
        http = httpx.Client(
            transport=httpx.MockTransport(routed(self.seen, self.bodies, sub=sub, with_id=with_id))
        )
        self._client = LinkedInClient(TOKEN, "member-1", version="202611", client=http)
        self._http = http
        self._args = (expires, write, public, wait, images)

    def go(self) -> bool:
        expires, write, public, wait, images = self._args

        def waiting(prompt: str) -> str:
            self.seen.append(("WAIT", ""))
            return wait(prompt) if wait else ""

        return run_check(
            client=self._client,
            http=self._http,
            token=TOKEN,
            member_id="member-1",
            expires=expires,
            today=TODAY,
            write=write,
            public=public,
            images=images,
            say=self.said.append,
            wait=waiting,
        )


def test_a_plain_check_confirms_the_token_and_posts_nothing() -> None:
    run = Run(expires=date(2027, 2, 12))
    assert run.go()
    assert run.seen == [("GET", "/v2/userinfo")]
    assert any("belongs to the configured member" in line for line in run.said)
    assert any("valid until 2027-02-12" in line for line in run.said)
    assert any("nothing was posted" in line for line in run.said)


def test_a_token_of_another_member_stops_the_check() -> None:
    run = Run(sub="someone-else", write=True)
    assert not run.go()
    assert run.seen == [("GET", "/v2/userinfo")]
    assert any("different member" in line for line in run.said)


def test_an_expired_token_stops_the_check_before_any_call() -> None:
    run = Run(expires=date(2020, 1, 1), write=True)
    assert not run.go()
    assert run.seen == []


def test_a_token_about_to_expire_still_works_and_says_so() -> None:
    run = Run(expires=date(2026, 12, 21))
    assert run.go()
    assert "expires in 5 day(s)" in run.said[0]


def test_the_test_post_is_made_for_connections_shown_and_then_deleted() -> None:
    run = Run(write=True)
    assert run.go()
    assert run.seen == [
        ("GET", "/v2/userinfo"),
        ("POST", "/rest/images"),
        ("PUT", "/dms-uploads/abc/uploaded-image/0"),
        ("POST", "/rest/posts"),
        ("WAIT", ""),
        ("DELETE", "/rest/posts/urn:li:share:99"),
    ]
    body = run.bodies[0]
    assert body["visibility"] == "CONNECTIONS"
    assert body["commentary"] == escape_text(TEST_TEXT) + "\n\n{hashtag|\\#|LeetCode}"
    assert TEST_TEXT in run.said


def test_the_test_post_can_be_made_public() -> None:
    run = Run(write=True, public=True)
    run.go()
    assert run.bodies[0]["visibility"] == "PUBLIC"


def test_the_test_post_is_deleted_even_when_the_wait_is_interrupted() -> None:
    def interrupt(prompt: str) -> str:
        raise KeyboardInterrupt

    run = Run(write=True, wait=interrupt)
    with pytest.raises(KeyboardInterrupt):
        run.go()
    assert run.seen[-1] == ("DELETE", "/rest/posts/urn:li:share:99")


def test_without_a_post_id_nothing_is_deleted_and_the_owner_is_told() -> None:
    run = Run(write=True, with_id=False)
    assert run.go()
    assert not any(method == "DELETE" for method, _ in run.seen)
    assert any("delete the test post by hand" in line for line in run.said)


def test_several_images_make_one_post_with_all_of_them() -> None:
    run = Run(write=True, images=3)
    assert run.go()
    uploads = [item for item in run.seen if item == ("PUT", "/dms-uploads/abc/uploaded-image/0")]
    assert len(uploads) == 3
    content = run.bodies[0]["content"]
    assert isinstance(content, dict)
    assert "multiImage" in content
