import json
from collections.abc import Callable

import httpx
import pytest

from devpulse.linkedin.client import (
    LinkedInClient,
    LinkedInImage,
    Refused,
    TokenRejected,
    TryLater,
    Uncertain,
    escape_text,
)

TOKEN = "tok-secret-value-1234567890"
UPLOAD_URL = "https://www.linkedin.com/dms-uploads/abc/uploaded-image/0?ca=x&ut=upload-secret"
Handler = Callable[[httpx.Request], httpx.Response]


def make_client(handler: Handler) -> LinkedInClient:
    transport = httpx.MockTransport(handler)
    return LinkedInClient(
        TOKEN, "abc123", version="202611", client=httpx.Client(transport=transport)
    )


def upload_handler(
    seen: list[httpx.Request],
    *,
    init_status: int = 200,
    put_status: int = 201,
    upload_url: str = UPLOAD_URL,
) -> Handler:
    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.method == "POST":
            if init_status >= 300:
                return httpx.Response(init_status, text="refused")
            value = {"uploadUrl": upload_url, "uploadUrlExpiresAt": 1, "image": "urn:li:image:C4E1"}
            return httpx.Response(200, json={"value": value})
        return httpx.Response(put_status)

    return handle


def post_handler(
    seen: list[httpx.Request], *, status: int = 201, text: str = "", with_id: bool = True
) -> Handler:
    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        headers = {"x-restli-id": "urn:li:share:99"} if with_id and status < 300 else {}
        return httpx.Response(status, headers=headers, text=text)

    return handle


IMAGE = LinkedInImage("urn:li:image:C4E1", "a code card")


def test_an_image_is_uploaded_in_two_steps_with_the_right_headers() -> None:
    seen: list[httpx.Request] = []
    urn = make_client(upload_handler(seen)).upload_image(b"image-bytes")
    assert urn == "urn:li:image:C4E1"
    start, put = seen
    assert (start.method, start.url.path, start.url.params["action"]) == (
        "POST",
        "/rest/images",
        "initializeUpload",
    )
    assert start.headers["authorization"] == f"Bearer {TOKEN}"
    assert start.headers["linkedin-version"] == "202611"
    assert start.headers["x-restli-protocol-version"] == "2.0.0"
    assert json.loads(start.content) == {
        "initializeUploadRequest": {"owner": "urn:li:person:abc123"}
    }
    assert (put.method, str(put.url), put.content) == ("PUT", UPLOAD_URL, b"image-bytes")
    assert put.headers["authorization"] == f"Bearer {TOKEN}"


def test_the_token_is_never_sent_to_an_upload_address_outside_linkedin() -> None:
    seen: list[httpx.Request] = []
    handler = upload_handler(seen, upload_url="https://uploads.example.invalid/x")
    with pytest.raises(Refused, match="outside its own hosts"):
        make_client(handler).upload_image(b"image-bytes")
    assert [request.method for request in seen] == ["POST"]


@pytest.mark.parametrize(
    ("init_status", "put_status", "expected"),
    [
        (401, 201, TokenRejected),
        (429, 201, TryLater),
        (503, 201, TryLater),
        (403, 201, Refused),
        (200, 500, TryLater),
        (200, 403, Refused),
    ],
)
def test_upload_failures_are_sorted_into_try_later_and_refused(
    init_status: int, put_status: int, expected: type[Exception]
) -> None:
    seen: list[httpx.Request] = []
    handler = upload_handler(seen, init_status=init_status, put_status=put_status)
    with pytest.raises(expected):
        make_client(handler).upload_image(b"x")


def test_a_network_failure_while_uploading_means_try_later() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("slow")

    with pytest.raises(TryLater, match="ConnectTimeout"):
        make_client(handle).upload_image(b"x")


def test_a_post_with_one_image_is_a_single_image_post() -> None:
    seen: list[httpx.Request] = []
    post_id = make_client(post_handler(seen)).create_post("hello", [IMAGE])
    assert post_id == "urn:li:share:99"
    request = seen[0]
    assert (request.method, request.url.path) == ("POST", "/rest/posts")
    body = json.loads(request.content)
    assert body["author"] == "urn:li:person:abc123"
    assert body["commentary"] == "hello"
    assert body["visibility"] == "PUBLIC"
    assert body["lifecycleState"] == "PUBLISHED"
    assert body["content"] == {"media": {"id": "urn:li:image:C4E1", "altText": "a code card"}}


def test_a_post_with_several_images_is_a_multi_image_post() -> None:
    seen: list[httpx.Request] = []
    second = LinkedInImage("urn:li:image:C4E2", "page two")
    make_client(post_handler(seen)).create_post("hello", [IMAGE, second])
    images = json.loads(seen[0].content)["content"]["multiImage"]["images"]
    assert [item["id"] for item in images] == ["urn:li:image:C4E1", "urn:li:image:C4E2"]


def test_a_post_without_images_has_no_content() -> None:
    seen: list[httpx.Request] = []
    make_client(post_handler(seen)).create_post("hello", [])
    assert "content" not in json.loads(seen[0].content)


def test_a_created_post_without_an_id_header_is_still_a_success() -> None:
    seen: list[httpx.Request] = []
    assert make_client(post_handler(seen, with_id=False)).create_post("hello", []) is None


def test_too_many_images_are_refused_before_anything_is_sent() -> None:
    seen: list[httpx.Request] = []
    images = [LinkedInImage(f"urn:li:image:{index}", "x") for index in range(21)]
    with pytest.raises(Refused, match="at most 20"):
        make_client(post_handler(seen)).create_post("hello", images)
    assert seen == []


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (401, TokenRejected),
        (429, TryLater),
        (400, Refused),
        (403, Refused),
        (422, Refused),
        (409, Uncertain),
        (500, Uncertain),
        (503, Uncertain),
        (302, Uncertain),
    ],
)
def test_create_failures_are_sorted_by_what_is_known_about_the_post(
    status: int, expected: type[Exception]
) -> None:
    seen: list[httpx.Request] = []
    with pytest.raises(expected):
        make_client(post_handler(seen, status=status)).create_post("hello", [])


def test_a_network_failure_during_the_create_call_is_uncertain() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    with pytest.raises(Uncertain, match="ReadTimeout"):
        make_client(handle).create_post("hello", [])


def test_an_uncertain_post_is_not_a_try_later_one() -> None:
    assert not issubclass(Uncertain, TryLater)
    assert not issubclass(Refused, TryLater)


def test_a_token_near_the_cut_of_a_long_answer_is_still_removed() -> None:
    seen: list[httpx.Request] = []
    text = "x" * 290 + TOKEN + " more"
    with pytest.raises(Refused) as caught:
        make_client(post_handler(seen, status=400, text=text)).create_post("hello", [])
    assert TOKEN not in str(caught.value)
    assert TOKEN[:8] not in str(caught.value)
    assert len(str(caught.value)) < 400


def test_the_text_is_escaped_for_littles_text_format() -> None:
    assert escape_text("plain words") == "plain words"
    assert escape_text("O(n) time, space_complexity") == r"O\(n\) time, space\_complexity"
    assert escape_text("a\\b") == "a\\\\b"
    reserved = "|{}@[]()<>#\\*_~"
    assert escape_text(reserved) == "".join("\\" + character for character in reserved)


def test_a_post_is_deleted_by_its_encoded_id() -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(204)

    make_client(handle).delete_post("urn:li:share:99")
    assert seen[0].method == "DELETE"
    assert seen[0].url.raw_path.decode().endswith("/rest/posts/urn%3Ali%3Ashare%3A99")
    assert seen[0].headers["linkedin-version"] == "202611"


@pytest.mark.parametrize(("status", "expected"), [(500, TryLater), (403, Refused)])
def test_a_failed_delete_is_sorted_like_other_errors(
    status: int, expected: type[Exception]
) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status)

    with pytest.raises(expected):
        make_client(handle).delete_post("urn:li:share:99")


def test_who_may_see_a_post_can_be_chosen() -> None:
    seen: list[httpx.Request] = []
    make_client(post_handler(seen)).create_post("hello", [], visibility="CONNECTIONS")
    assert json.loads(seen[0].content)["visibility"] == "CONNECTIONS"
