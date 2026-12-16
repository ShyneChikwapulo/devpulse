from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, timedelta

import pytest

from devpulse.analysis.schema import AnalysisResult
from devpulse.linkedin.client import (
    LinkedInError,
    LinkedInImage,
    Refused,
    TokenRejected,
    TryLater,
    Uncertain,
    escape_text,
)
from devpulse.linkedin.service import build_text, run_linkedin, token_check
from devpulse.linkedin.store import claim_next, list_deliveries
from devpulse.render.png import RasterError
from tests.analysis.golden import analysis
from tests.db.events import make_event
from tests.db.publish_support import NOW, OWNER, Sessions
from tests.db.test_linkedin_store import LATER, LONG_AGO, publish
from tests.publish.fakes import FakeRasterizer

LINK = "https://site.example.invalid/feed"


class FakeApi:
    def __init__(
        self,
        *,
        upload_error: LinkedInError | None = None,
        create_errors: Sequence[LinkedInError | None] = (),
        before_create: Callable[[], None] | None = None,
    ) -> None:
        self.events: list[str] = []
        self.uploads: list[bytes] = []
        self.posts: list[tuple[str, list[LinkedInImage]]] = []
        self._upload_error = upload_error
        self._create_errors = list(create_errors)
        self._before_create = before_create

    def upload_image(self, data: bytes) -> str:
        self.events.append("upload")
        if self._upload_error is not None:
            raise self._upload_error
        self.uploads.append(data)
        return f"urn:li:image:{len(self.uploads)}"

    def create_post(self, text: str, images: Sequence[LinkedInImage]) -> str | None:
        self.events.append("create")
        if self._before_create is not None:
            self._before_create()
        error = self._create_errors.pop(0) if self._create_errors else None
        if error is not None:
            raise error
        self.posts.append((text, list(images)))
        return f"urn:li:share:{len(self.posts)}"


def run(
    sessions: Sessions,
    api: FakeApi,
    *,
    rasterizer: FakeRasterizer | None = None,
    since: datetime = LONG_AGO,
    now: datetime = NOW,
) -> tuple[str, ...]:
    return run_linkedin(
        sessions,
        api,
        rasterizer or FakeRasterizer(),
        owner_id=OWNER,
        link_url=LINK,
        since=since,
        now=now,
    )


def statuses(sessions: Sessions) -> list[str]:
    with sessions() as session:
        return [item.status for item in list_deliveries(session, OWNER)]


def test_a_merged_post_is_posted_with_its_caption_its_cards_and_the_link(
    sessions: Sessions,
) -> None:
    post_id = publish(sessions, number=1, slug="two-sum")
    api = FakeApi()
    rasterizer = FakeRasterizer()
    lines = run(sessions, api, rasterizer=rasterizer)
    assert lines == ("LinkedIn: 1 post(s) queued", f"LinkedIn: post {post_id} was posted")
    text, images = api.posts[0]
    caption = " ".join(AnalysisResult.model_validate(analysis()).caption.split())
    assert escape_text(caption) in text
    assert LINK in text
    assert text.startswith(escape_text(caption))
    assert "LeetCode 1: Two Sum \\(" in text
    assert text.endswith("{hashtag|\\#|CodingInterview}")
    assert text.count("(") == text.count("\\(")
    assert len(images) == len(api.uploads) == len(rasterizer.calls)
    assert images[0].alt.startswith("Code card 1 of ")
    with sessions() as session:
        record = list_deliveries(session, OWNER)[0]
    assert (record.status, record.attempts, record.post_urn) == ("sent", 1, "urn:li:share:1")


def test_the_start_of_the_create_call_is_saved_before_the_call_is_made(
    sessions: Sessions,
) -> None:
    publish(sessions, number=1, slug="two-sum")
    seen: list[tuple[str, bool]] = []

    def look() -> None:
        with sessions() as session:
            record = list_deliveries(session, OWNER)[0]
        seen.append((record.status, record.create_started_at is not None))

    run(sessions, FakeApi(before_create=look))
    assert seen == [("sending", True)]


def test_a_post_that_was_sent_is_never_sent_again(sessions: Sessions) -> None:
    publish(sessions, number=1, slug="two-sum")
    api = FakeApi()
    run(sessions, api)
    assert run(sessions, api) == ()
    assert len(api.posts) == 1


def test_nothing_before_the_start_date_is_sent(sessions: Sessions) -> None:
    publish(sessions, number=1, slug="two-sum")
    api = FakeApi()
    assert run(sessions, api, since=datetime.now(UTC) + timedelta(days=1)) == ()
    assert api.events == []
    assert statuses(sessions) == []


def test_a_rejected_token_leaves_the_post_pending_and_asks_for_a_new_sign_in(
    sessions: Sessions,
) -> None:
    publish(sessions, number=1, slug="two-sum")
    api = FakeApi(create_errors=[TokenRejected("LinkedIn answered 401: expired")])
    lines = run(sessions, api)
    assert any("Sign in again" in line for line in lines)
    assert statuses(sessions) == ["pending"]
    assert api.posts == []


def test_a_try_later_error_leaves_the_post_pending_and_stops_the_pass(
    sessions: Sessions,
) -> None:
    publish(sessions, number=1, slug="two-sum")
    publish(sessions, number=2, slug="add-two-numbers")
    api = FakeApi(create_errors=[TryLater("LinkedIn answered 429: slow down")])
    lines = run(sessions, api)
    assert any("will be tried again" in line for line in lines)
    assert statuses(sessions) == ["pending", "pending"]
    assert api.events.count("create") == 1


def test_a_refused_post_fails_and_the_next_one_is_still_sent(sessions: Sessions) -> None:
    publish(sessions, number=1, slug="two-sum")
    publish(sessions, number=2, slug="add-two-numbers")
    api = FakeApi(create_errors=[Refused("LinkedIn answered 422: no")])
    lines = run(sessions, api)
    assert any("will not be tried again" in line for line in lines)
    assert statuses(sessions) == ["failed", "sent"]
    assert len(api.posts) == 1


def test_an_uncertain_post_is_reported_and_never_sent_again_by_itself(
    sessions: Sessions,
) -> None:
    publish(sessions, number=1, slug="two-sum")
    first = FakeApi(create_errors=[Uncertain("could not reach LinkedIn: ReadTimeout")])
    lines = run(sessions, first)
    assert any("may or may not have been posted" in line for line in lines)
    assert statuses(sessions) == ["uncertain"]
    second = FakeApi()
    again = run(sessions, second)
    assert again == ("LinkedIn: 1 post(s) wait for you to check LinkedIn",)
    assert second.events == []


def test_a_failed_upload_means_the_create_call_is_never_made(sessions: Sessions) -> None:
    publish(sessions, number=1, slug="two-sum")
    api = FakeApi(upload_error=TryLater("the connection timed out"))
    run(sessions, api)
    assert api.events == ["upload"]
    with sessions() as session:
        record = list_deliveries(session, OWNER)[0]
    assert (record.status, record.create_started_at) == ("pending", None)


def test_a_browser_failure_means_nothing_is_uploaded_and_the_post_waits(
    sessions: Sessions,
) -> None:
    publish(sessions, number=1, slug="two-sum")
    api = FakeApi()
    lines = run(sessions, api, rasterizer=FakeRasterizer(error=RasterError("no browser")))
    assert api.events == []
    assert any("could not render card 1" in line for line in lines)
    assert statuses(sessions) == ["pending"]


def test_a_delivery_left_unsent_by_a_stopped_run_is_picked_up_again(
    sessions: Sessions,
) -> None:
    publish(sessions, number=1, slug="two-sum")
    api = FakeApi()
    run(sessions, FakeApi(create_errors=[TryLater("later")]))
    with sessions.begin() as session:
        assert claim_next(session, OWNER, now=NOW) is not None
    lines = run(sessions, api, now=LATER)
    assert lines[0].startswith("LinkedIn: 1 post(s) that a stopped run left unsent")
    assert statuses(sessions) == ["sent"]


def test_the_text_is_refused_when_it_is_too_long() -> None:
    result = AnalysisResult.model_validate(analysis()).model_copy(update={"caption": "x" * 3000})
    with pytest.raises(Refused, match="3000"):
        build_text(make_event(), result, LINK)


def test_the_link_is_left_out_when_none_is_set() -> None:
    result = AnalysisResult.model_validate(analysis())
    assert "https" not in build_text(make_event(), result, None)


@pytest.mark.parametrize(
    ("today", "message", "usable"),
    [
        (date(2027, 1, 1), None, True),
        (date(2027, 2, 1), "expires in 12 day(s)", True),
        (date(2027, 2, 13), "expires in 0 day(s)", True),
        (date(2027, 2, 14), "expired on 2027-02-13", False),
    ],
)
def test_the_token_is_checked_against_its_expiry_date(
    today: date, message: str | None, usable: bool
) -> None:
    line, can_use = token_check(date(2027, 2, 13), today)
    assert can_use is usable
    if message is None:
        assert line is None
    else:
        assert line is not None
        assert message in line


def test_no_expiry_date_means_no_check() -> None:
    assert token_check(None, date(2030, 1, 1)) == (None, True)
