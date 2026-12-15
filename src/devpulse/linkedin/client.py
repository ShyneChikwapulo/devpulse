import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

API_URL = "https://api.linkedin.com"
MAX_IMAGES = 20
MAX_READ_CHARS = 2000
MAX_MESSAGE_CHARS = 300
UPLOAD_HOSTS = ("linkedin.com", "licdn.com")
RESERVED = re.compile(r"([|{}@\[\]()<>#\\*_~])")


def escape_text(text: str) -> str:
    """Put a backslash before every character that LinkedIn's little text format reserves."""
    return RESERVED.sub(r"\\\1", text)


class LinkedInError(Exception):
    """Something went wrong with LinkedIn. The subclasses say what is known about the post."""


class TryLater(LinkedInError):
    """Nothing was created. The delivery is tried again on a later tick."""


class TokenRejected(TryLater):
    """LinkedIn does not accept the access token. It has probably expired."""


class Refused(LinkedInError):
    """LinkedIn clearly refused the request, so repeating it would not help."""


class Uncertain(LinkedInError):
    """The create call may have worked. DevPulse never repeats it, the owner decides."""


@dataclass(frozen=True)
class LinkedInImage:
    urn: str
    alt: str


def _upload_url_is_linkedin(url: str) -> bool:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and any(
        host == name or host.endswith("." + name) for name in UPLOAD_HOSTS
    )


class LinkedInClient:
    """The few LinkedIn calls DevPulse needs: upload an image and create a post."""

    def __init__(
        self,
        access_token: str,
        member_id: str,
        *,
        version: str,
        client: httpx.Client | None = None,
        base_url: str = API_URL,
    ) -> None:
        self._token = access_token
        self._author = f"urn:li:person:{member_id}"
        self._version = version
        self._http = client or httpx.Client(timeout=30.0)
        self._base = base_url.rstrip("/")

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._token}",
            "Linkedin-Version": self._version,
            "X-Restli-Protocol-Version": "2.0.0",
            "Content-Type": "application/json",
        }

    def _describe(self, response: httpx.Response) -> str:
        text = response.text[:MAX_READ_CHARS].replace(self._token, "***")
        text = " ".join(text.split())
        return f"LinkedIn answered {response.status_code}: {text[:MAX_MESSAGE_CHARS]}"

    def _send(
        self,
        method: str,
        url: str,
        *,
        creating: bool = False,
        headers: dict[str, str] | None = None,
        **options: Any,
    ) -> httpx.Response:
        try:
            return self._http.request(
                method, url, headers=self._headers() if headers is None else headers, **options
            )
        except httpx.HTTPError as error:
            message = f"could not reach LinkedIn: {type(error).__name__}"
            if creating:
                raise Uncertain(message) from None
            raise TryLater(message) from None

    def _check(self, response: httpx.Response, *, creating: bool) -> None:
        status = response.status_code
        if status < 300:
            return
        message = self._describe(response)
        if status == 401:
            raise TokenRejected(message)
        if status == 429:
            raise TryLater(message)
        if creating and (status == 409 or status >= 500):
            raise Uncertain(message)
        if not creating and status >= 500:
            raise TryLater(message)
        if 400 <= status < 500:
            raise Refused(message)
        if creating:
            raise Uncertain(message)
        raise TryLater(message)

    def upload_image(self, data: bytes) -> str:
        """Upload one image and return its URN. Nothing is posted by this."""
        started = self._send(
            "POST",
            f"{self._base}/rest/images",
            params={"action": "initializeUpload"},
            json={"initializeUploadRequest": {"owner": self._author}},
        )
        self._check(started, creating=False)
        try:
            value = started.json()["value"]
            upload_url = str(value["uploadUrl"])
            urn = str(value["image"])
        except (ValueError, KeyError, TypeError):
            raise TryLater("LinkedIn's answer to the upload request was not understood") from None
        if not urn.startswith("urn:li:image:"):
            raise TryLater("LinkedIn's answer to the upload request held no image id")
        if not _upload_url_is_linkedin(upload_url):
            raise Refused("LinkedIn gave an upload address outside its own hosts, so none was used")
        uploaded = self._send(
            "PUT",
            upload_url,
            headers={"Authorization": f"Bearer {self._token}"},
            content=data,
        )
        self._check(uploaded, creating=False)
        return urn

    def create_post(
        self, text: str, images: Sequence[LinkedInImage], *, visibility: str = "PUBLIC"
    ) -> str | None:
        """Create the post and return its id. Record that this call started before making it.

        The text must already be escaped with escape_text. One image makes a single image post,
        and several make a multi image post.
        """
        if len(images) > MAX_IMAGES:
            raise Refused(f"LinkedIn takes at most {MAX_IMAGES} images in one post")
        body: dict[str, Any] = {
            "author": self._author,
            "commentary": text,
            "visibility": visibility,
            "distribution": {
                "feedDistribution": "MAIN_FEED",
                "targetEntities": [],
                "thirdPartyDistributionChannels": [],
            },
            "lifecycleState": "PUBLISHED",
            "isReshareDisabledByAuthor": False,
        }
        if len(images) == 1:
            body["content"] = {"media": {"id": images[0].urn, "altText": images[0].alt}}
        elif images:
            body["content"] = {
                "multiImage": {
                    "images": [{"id": image.urn, "altText": image.alt} for image in images]
                }
            }
        response = self._send("POST", f"{self._base}/rest/posts", creating=True, json=body)
        self._check(response, creating=True)
        post_id = response.headers.get("x-restli-id")
        return str(post_id) if post_id else None

    def delete_post(self, urn: str) -> None:
        """Delete a post. Deleting one that is already gone also succeeds."""
        response = self._send("DELETE", f"{self._base}/rest/posts/{quote(urn, safe='')}")
        self._check(response, creating=False)
