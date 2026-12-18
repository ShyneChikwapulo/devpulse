import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Protocol

from sqlalchemy.orm import Session, sessionmaker

from devpulse.analysis.schema import AnalysisResult
from devpulse.core.events import SolutionEvent
from devpulse.core.note import owner_note
from devpulse.db.models import DeliveryStatus, PublicationPost
from devpulse.linkedin.client import (
    MAX_IMAGES,
    LinkedInError,
    LinkedInImage,
    Refused,
    TokenRejected,
    TryLater,
    Uncertain,
    escape_text,
)
from devpulse.linkedin.store import (
    claim_next,
    list_deliveries,
    mark_create_started,
    mark_failed,
    mark_pending,
    mark_sent,
    mark_uncertain,
    queue_deliveries,
    recover_stalled,
)
from devpulse.publish.post_file import language_name
from devpulse.render.html import render_cards
from devpulse.render.layout import CodeDoesNotFit
from devpulse.render.png import RasterError, Rasterizer

Sessions = sessionmaker[Session]

MAX_TEXT_UNITS = 3000
MAX_PER_TICK = 3
STALL_AFTER = timedelta(minutes=15)
WARN_DAYS = 14


class LinkedInApi(Protocol):
    def upload_image(self, data: bytes) -> str: ...

    def create_post(self, text: str, images: Sequence[LinkedInImage]) -> str | None: ...


@dataclass(frozen=True)
class Outcome:
    line: str
    sent: bool
    stop: bool
    uncertain: bool = False


def _line(text: str) -> str:
    return " ".join(text.split())


def _cost(big_o: str) -> str:
    return _line(big_o.replace("`", "")) or "unknown"


_LANGUAGE_TAGS = {"C#": "CSharp", "C++": "Cpp", "F#": "FSharp"}
_TECHNIQUE_TAGS = {"bfs": "BFS", "dfs": "DFS"}
MAX_TECHNIQUE_TAGS = 2


def _camel(name: str) -> str:
    words: list[str] = []
    word = ""
    for char in name + " ":
        if char.isascii() and char.isalnum():
            word += char
        elif word:
            words.append(word[0].upper() + word[1:])
            word = ""
    return "".join(words)


def hashtag_names(language: str, techniques: list[str]) -> list[str]:
    """LeetCode, the language, up to two techniques and CodingInterview, without repeats."""
    names = ["LeetCode"]
    seen = {"leetcode", "codinginterview"}
    candidates = [_LANGUAGE_TAGS.get(language) or _camel(language)]
    candidates += [_TECHNIQUE_TAGS.get(item) or _camel(item) for item in techniques]
    chosen = 0
    for index, tag in enumerate(candidates):
        is_technique = index > 0
        if not tag or tag.lower() in seen:
            continue
        if is_technique and chosen == MAX_TECHNIQUE_TAGS:
            break
        seen.add(tag.lower())
        names.append(tag)
        if is_technique:
            chosen += 1
    names.append("CodingInterview")
    return names


def hashtag_line(language: str, techniques: list[str]) -> str:
    """The hashtags as LinkedIn hashtag templates, which must not be escaped."""
    return " ".join(f"{{hashtag|\\#|{name}}}" for name in hashtag_names(language, techniques))


def build_text(event: SolutionEvent, result: AnalysisResult, link_url: str | None) -> str:
    """The text of the post: caption, heading, costs, an optional link and hashtags."""
    problem = event.problem
    language = language_name(event.submission.language)
    lines = [
        _line(result.caption),
        "",
        f"LeetCode {problem.number}: {_line(problem.title)} ({language})",
        f"Time {_cost(result.time_complexity.big_o)} \u00b7 "
        f"Space {_cost(result.space_complexity.big_o)}",
    ]
    note = owner_note(event.submission.code)
    if note:
        lines += ["", f"My note: {note}"]
    if link_url:
        lines += ["", link_url]
    text = escape_text("\n".join(lines))
    text = f"{text}\n\n{hashtag_line(language, result.techniques)}"
    if len(text.encode("utf-16-le")) // 2 > MAX_TEXT_UNITS:
        raise Refused(
            f"the post text is longer than the {MAX_TEXT_UNITS} characters LinkedIn allows"
        )
    return text


def _alt(event: SolutionEvent, number: int, total: int) -> str:
    problem = event.problem
    return f"Code card {number} of {total} for LeetCode {problem.number}: {_line(problem.title)}"


def render_pngs(event: SolutionEvent, rasterizer: Rasterizer) -> list[bytes]:
    """Render the post's cards as PNG, which LinkedIn accepts."""
    try:
        cards = render_cards(event)
    except CodeDoesNotFit as error:
        raise Refused(f"the code cannot be shown on cards: {error}") from error
    if len(cards) > MAX_IMAGES:
        raise Refused(f"the post has {len(cards)} cards and LinkedIn takes at most {MAX_IMAGES}")
    images: list[bytes] = []
    with tempfile.TemporaryDirectory(prefix="devpulse-linkedin-") as work:
        for number, html in enumerate(cards, start=1):
            target = Path(work) / f"card-{number}.png"
            try:
                rasterizer.rasterize(html, target)
                images.append(target.read_bytes())
            except (RasterError, OSError) as error:
                raise TryLater(f"could not render card {number}: {error}") from error
    return images


def _snapshot(
    sessions: Sessions, publication_id: int, post_id: int
) -> tuple[SolutionEvent, AnalysisResult]:
    with sessions() as session:
        row = session.get(PublicationPost, (publication_id, post_id))
    if row is None:
        raise Refused("the saved copy of the post is missing")
    return SolutionEvent.model_validate(row.event), AnalysisResult.model_validate(row.result)


def _after_failure(
    sessions: Sessions, delivery_id: int, post_id: int, error: LinkedInError, now: datetime
) -> Outcome:
    message = str(error)
    with sessions.begin() as session:
        if isinstance(error, Uncertain):
            mark_uncertain(session, delivery_id, error=message, now=now)
        elif isinstance(error, Refused):
            mark_failed(session, delivery_id, error=message, now=now)
        else:
            mark_pending(session, delivery_id, error=message, now=now)
    if isinstance(error, TokenRejected):
        line = (
            "LinkedIn: the access token was rejected, so nothing was posted. "
            f"Sign in again. ({message})"
        )
        return Outcome(line, sent=False, stop=True)
    if isinstance(error, Uncertain):
        line = (
            f"LinkedIn: post {post_id} may or may not have been posted. Check LinkedIn and record "
            f"the result. It will not be tried again by itself. ({message})"
        )
        return Outcome(line, sent=False, stop=True, uncertain=True)
    if isinstance(error, Refused):
        line = f"LinkedIn: post {post_id} was refused and will not be tried again ({message})"
        return Outcome(line, sent=False, stop=False)
    return Outcome(
        f"LinkedIn: post {post_id} will be tried again ({message})", sent=False, stop=True
    )


def deliver_next(
    sessions: Sessions,
    client: LinkedInApi,
    rasterizer: Rasterizer,
    *,
    owner_id: str,
    link_url: str | None,
    now: datetime,
) -> Outcome | None:
    """Send the oldest pending delivery. Returns None when there is nothing to send.

    The delivery is committed as sending before anything is built or sent, and the start of the
    create call is committed before the call is made, so a stopped run can tell what happened.
    """
    with sessions.begin() as session:
        record = claim_next(session, owner_id, now=now)
    if record is None:
        return None
    try:
        event, result = _snapshot(sessions, record.publication_id, record.post_id)
        text = build_text(event, result, link_url)
        pngs = render_pngs(event, rasterizer)
        images = [
            LinkedInImage(client.upload_image(data), _alt(event, number, len(pngs)))
            for number, data in enumerate(pngs, start=1)
        ]
        with sessions.begin() as session:
            mark_create_started(session, record.id, now=now)
        urn = client.create_post(text, images)
    except LinkedInError as error:
        return _after_failure(sessions, record.id, record.post_id, error, now)
    with sessions.begin() as session:
        mark_sent(session, record.id, post_urn=urn, now=now)
    return Outcome(f"LinkedIn: post {record.post_id} was posted", sent=True, stop=False)


def token_check(expires: date | None, today: date) -> tuple[str | None, bool]:
    """A line about the access token, if one is due, and whether it can still be used."""
    if expires is None:
        return None, True
    left = (expires - today).days
    if left < 0:
        return f"LinkedIn: the access token expired on {expires.isoformat()}. Sign in again.", False
    if left <= WARN_DAYS:
        return f"LinkedIn: the access token expires in {left} day(s). Sign in again soon.", True
    return None, True


def run_linkedin(
    sessions: Sessions,
    client: LinkedInApi,
    rasterizer: Rasterizer,
    *,
    owner_id: str,
    link_url: str | None,
    since: datetime,
    now: datetime,
    max_posts: int = MAX_PER_TICK,
) -> tuple[str, ...]:
    """One pass: settle stopped deliveries, queue new ones, then send up to max_posts."""
    lines: list[str] = []
    with sessions.begin() as session:
        back, unsure = recover_stalled(session, owner_id, now=now, older_than=STALL_AFTER)
        added = queue_deliveries(session, owner_id, since=since)
    if back:
        lines.append(f"LinkedIn: {back} post(s) that a stopped run left unsent will be tried again")
    if unsure:
        lines.append(
            f"LinkedIn: {unsure} post(s) that a stopped run may have sent are now uncertain"
        )
    if added:
        lines.append(f"LinkedIn: {added} post(s) queued")
    reported_uncertain = False
    for _ in range(max_posts):
        outcome = deliver_next(
            sessions, client, rasterizer, owner_id=owner_id, link_url=link_url, now=now
        )
        if outcome is None:
            break
        lines.append(outcome.line)
        reported_uncertain = reported_uncertain or outcome.uncertain
        if outcome.stop:
            break
    with sessions() as session:
        waiting = len(list_deliveries(session, owner_id, [DeliveryStatus.UNCERTAIN]))
    if waiting and not reported_uncertain:
        lines.append(f"LinkedIn: {waiting} post(s) wait for you to check LinkedIn")
    return tuple(lines)
