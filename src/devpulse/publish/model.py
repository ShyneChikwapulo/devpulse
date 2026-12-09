from dataclasses import dataclass


@dataclass(frozen=True)
class PublishFile:
    """One file to write into the portfolio repository, with its path relative to the root."""

    path: str
    content: bytes


@dataclass(frozen=True)
class PlannedCommit:
    message: str
    files: tuple[PublishFile, ...]


@dataclass(frozen=True)
class PullRequest:
    number: int
    url: str
    state: str
    merged: bool
