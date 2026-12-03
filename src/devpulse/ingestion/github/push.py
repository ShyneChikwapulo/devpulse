from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from devpulse.ingestion.leethub.builder import FileChange

Status = Literal["added", "modified", "removed"]


class InvalidPush(ValueError):
    """Raised when a payload is not a usable GitHub push event."""


class _Loose(BaseModel):
    model_config = ConfigDict(extra="ignore")


class _Repository(_Loose):
    full_name: str
    default_branch: str


class _Commit(_Loose):
    id: str
    timestamp: datetime
    added: list[str] = Field(default_factory=list)
    modified: list[str] = Field(default_factory=list)
    removed: list[str] = Field(default_factory=list)

    @field_validator("timestamp")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("commit timestamps must carry a UTC offset")
        return value


class _Push(_Loose):
    ref: str
    after: str = Field(pattern=r"^[0-9a-f]{40}$")
    deleted: bool = False
    repository: _Repository
    commits: list[_Commit] = Field(default_factory=list)
    head_commit: _Commit | None = None


@dataclass(frozen=True)
class PushSummary:
    repository: str
    commit_sha: str
    occurred_at: datetime
    changes: tuple[FileChange, ...]
    commit_count: int


def _net_changes(commits: Sequence[_Commit]) -> tuple[FileChange, ...]:
    """Combine the commits of one push into one change per path, oldest commit first."""
    status: dict[str, Status] = {}
    for commit in commits:
        for path in commit.removed:
            if status.get(path) == "added":
                del status[path]
            else:
                status[path] = "removed"
        for path in commit.added:
            status[path] = "modified" if status.get(path) == "removed" else "added"
        for path in commit.modified:
            if status.get(path) != "added":
                status[path] = "modified"
    return tuple(FileChange(path, state) for path, state in status.items())


def parse_push(payload: Mapping[str, Any]) -> PushSummary | None:
    """Summarise a GitHub push event, or return None when it carries nothing to process.

    Pushes to branches other than the default branch, branch deletions and pushes without
    commits return None. A payload that is not a push event raises InvalidPush.
    """
    try:
        push = _Push.model_validate(payload)
    except ValidationError as error:
        raise InvalidPush(str(error)) from error
    if push.deleted or push.ref != f"refs/heads/{push.repository.default_branch}":
        return None
    if not push.commits:
        return None
    latest = push.head_commit or push.commits[-1]
    return PushSummary(
        repository=push.repository.full_name,
        commit_sha=push.after,
        occurred_at=latest.timestamp,
        changes=_net_changes(push.commits),
        commit_count=len(push.commits),
    )
