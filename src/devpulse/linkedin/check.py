from collections.abc import Callable
from datetime import date
from io import BytesIO

import httpx
from PIL import Image, ImageDraw

from devpulse.linkedin.client import LinkedInClient, LinkedInImage, escape_text
from devpulse.linkedin.login import fetch_member_id
from devpulse.linkedin.service import token_check

TEST_TEXT = (
    "DevPulse test, removed right away. O(n) time, space_complexity, {a|b}, #notatag, "
    "@nobody, [x], <y>, ~z, *w"
)


def sample_card() -> bytes:
    image = Image.new("RGB", (1200, 630), (15, 23, 42))
    ImageDraw.Draw(image).text((60, 60), "DevPulse test image", fill=(248, 250, 252))
    buffer = BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def run_check(
    *,
    client: LinkedInClient,
    http: httpx.Client,
    token: str,
    member_id: str,
    expires: date | None,
    today: date,
    write: bool,
    public: bool,
    images: int = 1,
    say: Callable[[str], None],
    wait: Callable[[str], str],
) -> bool:
    """Check the token, and with write post a test post, show it, and delete it again."""
    warning, usable = token_check(expires, today)
    if warning:
        say(warning)
    if not usable:
        return False
    if fetch_member_id(http, token) != member_id:
        say("the token belongs to a different member than DEVPULSE_LINKEDIN_MEMBER_ID")
        return False
    say("the token works and belongs to the configured member")
    if expires is not None and warning is None:
        say(f"the access token is treated as valid until {expires.isoformat()}")
    if not write:
        say("nothing was posted. Run check --write to post a test post and remove it again")
        return True
    uploaded = [
        LinkedInImage(client.upload_image(sample_card()), f"DevPulse test image {n + 1}")
        for n in range(images)
    ]
    say(f"uploaded {images} test image(s)")
    audience = "everyone" if public else "your connections"
    post = client.create_post(
        f"{escape_text(TEST_TEXT)}\n\n{{hashtag|\\#|LeetCode}}",
        uploaded,
        visibility="PUBLIC" if public else "CONNECTIONS",
    )
    say(f"created a test post visible to {audience}. Open LinkedIn and check that it reads:")
    say(TEST_TEXT)
    say("A hashtag follows it, which should show as a link: #LeetCode")
    if post is None:
        say("LinkedIn gave no post id, so delete the test post by hand")
        return True
    try:
        wait("Press Enter to delete the test post: ")
    finally:
        client.delete_post(post)
        say("deleted the test post")
    return True
