from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol

from sqlalchemy.orm import Session, sessionmaker

from devpulse.poll.cursor import get_cursor, save_cursor
from devpulse.poll.history import ChangedFile, CommitInfo, CursorLost, GitHubHistory
from devpulse.service.app import Delivery, Receipt

ZERO_SHA = "0" * 40


class PollError(Exception):
    """A request that cannot be carried out. The message says why and what to do instead."""


class Sink(Protocol):
    def accept(self, delivery: Delivery) -> Receipt: ...


@dataclass(frozen=True)
class PollResult:
    outcome: str
    lines: tuple[str, ...]


def commit_entry(sha: str, timestamp: datetime, changes: Sequence[ChangedFile]) -> dict[str, Any]:
    """One commit in the shape of a GitHub push event."""
    return {
        "id": sha,
        "timestamp": timestamp.isoformat(),
        "added": [change.path for change in changes if change.status == "added"],
        "modified": [change.path for change in changes if change.status == "modified"],
        "removed": [change.path for change in changes if change.status == "removed"],
    }


def build_push_payload(
    repository: str, branch: str, before: str, commits: Sequence[dict[str, Any]]
) -> dict[str, Any]:
    """A push event for commits that were read by polling, so the webhook's path can process it."""
    head = commits[-1]
    return {
        "ref": f"refs/heads/{branch}",
        "before": before,
        "after": head["id"],
        "deleted": False,
        "repository": {"full_name": repository, "default_branch": branch},
        "commits": list(commits),
        "head_commit": head,
        "pusher": {"name": "devpulse-poller"},
    }


def _restart(
    sessions: sessionmaker[Session],
    history: GitHubHistory,
    owner_id: str,
    repository: str,
    branch: str,
    reason: str,
) -> PollResult:
    head = history.head_sha(branch)
    with sessions.begin() as session:
        save_cursor(session, owner_id, repository, branch, head)
    line = (
        f"warning: {reason}, so DevPulse started again from {head[:10]} and the commits in "
        "between were not read. Use the import command for any solution that is missing"
    )
    return PollResult("restarted", (line,))


def poll_repository(
    sessions: sessionmaker[Session],
    history: GitHubHistory,
    sink: Sink,
    *,
    owner_id: str,
    repository: str,
    now: datetime,
    settle: timedelta,
    max_commits: int,
) -> PollResult:
    """Read the commits that are new since the last time and hand them over as one push event.

    The first run only remembers where the branch is. Commits younger than the settle time are
    left for the next run, so a solution that LeetHub is still writing is never read half done.
    The delivery id comes from the range of commits, so reading a range twice stores it once,
    and a crash between storing and moving the cursor repeats harmlessly.
    """
    with sessions() as session:
        cursor = get_cursor(session, owner_id, repository)
        known = None if cursor is None else (cursor.branch, cursor.last_sha)
    if known is None:
        branch = history.default_branch()
        head = history.head_sha(branch)
        with sessions.begin() as session:
            save_cursor(session, owner_id, repository, branch, head)
        line = (
            f"now following {repository} ({branch}) from {head[:10]}; "
            "older solutions are added with the import command"
        )
        return PollResult("initialised", (line,))
    branch, last = known
    try:
        comparison = history.compare(last, branch)
    except CursorLost as error:
        return _restart(sessions, history, owner_id, repository, branch, str(error))
    if comparison.status in ("behind", "diverged"):
        reason = f"the history of {branch} no longer contains the commit {last[:10]}"
        return _restart(sessions, history, owner_id, repository, branch, reason)
    ready: list[CommitInfo] = []
    for commit in comparison.commits:
        if commit.timestamp > now - settle:
            break
        ready.append(commit)
    ready = ready[:max_commits]
    if not ready:
        return PollResult("waiting" if comparison.commits else "unchanged", ())
    entries = [
        commit_entry(commit.sha, commit.timestamp, history.commit_changes(commit.sha))
        for commit in ready
    ]
    after = ready[-1].sha
    payload = build_push_payload(repository, branch, last, entries)
    delivery_id = f"poll-{repository.replace('/', '_')}-{last[:12]}-{after[:12]}"
    receipt = sink.accept(Delivery(delivery_id, "push", payload))
    with sessions.begin() as session:
        save_cursor(session, owner_id, repository, branch, after)
    noun = "commit" if len(ready) == 1 else "commits"
    suffix = "" if receipt is Receipt.STORED else " (already stored)"
    return PollResult("ingested", (f"read {len(ready)} new {noun} from {repository}{suffix}",))


def import_folder(
    history: GitHubHistory, sink: Sink, *, repository: str, folder: str, now: datetime
) -> PollResult:
    """Queue one existing folder of the repository, as it is at the head of the branch.

    The head is used so that the topics index at that commit includes the problem. The folder's
    own last commit gives the time of the solution.
    """
    name = folder.strip("/")
    if not name or ".." in name.split("/"):
        raise PollError("give the name of a folder in the repository, such as 0001-two-sum")
    branch = history.default_branch()
    head = history.head_sha(branch)
    files = history.list_folder(name, head)
    if not files:
        raise PollError(f"{name} is not a folder with files in {repository} ({branch})")
    last = history.last_commit_of(name, branch)
    stamp = last.timestamp if last is not None else now
    entry = {
        "id": head,
        "timestamp": stamp.isoformat(),
        "added": list(files),
        "modified": [],
        "removed": [],
    }
    payload = build_push_payload(repository, branch, ZERO_SHA, [entry])
    delivery_id = f"import-{repository.replace('/', '_')}-{name.replace('/', '_')}-{head[:12]}"
    receipt = sink.accept(Delivery(delivery_id, "push", payload))
    if receipt is Receipt.STORED:
        line = f"queued {name} from {repository} at {head[:10]} for processing"
        return PollResult("imported", (line,))
    return PollResult("duplicate", (f"{name} was already imported at {head[:10]}",))
