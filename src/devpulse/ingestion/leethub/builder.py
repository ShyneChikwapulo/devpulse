from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol

from pydantic import ValidationError

from devpulse.core.events import Problem, Provenance, SolutionEvent, Submission
from devpulse.ingestion.leethub.paths import SolutionPath, parse_solution_path
from devpulse.ingestion.leethub.readme import (
    LeetHubParseError,
    parse_problem_header,
    parse_topics_index,
)

SOURCE = "leethub-github"
ROOT_README = "README.md"


class RepositoryReader(Protocol):
    def read_text(self, path: str, ref: str) -> str:
        """Return the file at path as of ref. Raise FileNotFoundError if it does not exist."""
        ...


@dataclass(frozen=True)
class FileChange:
    path: str
    status: Literal["added", "modified", "removed"]


@dataclass(frozen=True)
class ParseFailure:
    path: str
    reason: str


@dataclass(frozen=True)
class ParseOutcome:
    events: tuple[SolutionEvent, ...]
    failures: tuple[ParseFailure, ...]


def events_from_changes(
    changes: Iterable[FileChange],
    *,
    repository: str,
    commit_sha: str,
    occurred_at: datetime,
    source_event_id: str,
    reader: RepositoryReader,
) -> ParseOutcome:
    """Turn the changed files of a push into SolutionEvents.

    Only added or modified solution files produce events. A file that cannot be parsed is
    reported as a failure and does not stop the others.
    """
    events: list[SolutionEvent] = []
    failures: list[ParseFailure] = []
    topics_index: Mapping[str, tuple[str, ...]] | None = None
    seen: set[str] = set()
    for change in changes:
        if change.status == "removed" or change.path in seen:
            continue
        solution = parse_solution_path(change.path)
        if solution is None:
            continue
        seen.add(change.path)
        try:
            if topics_index is None:
                topics_index = _read_topics(reader, commit_sha)
            events.append(
                _build_event(
                    solution,
                    path=change.path,
                    repository=repository,
                    commit_sha=commit_sha,
                    occurred_at=occurred_at,
                    source_event_id=source_event_id,
                    reader=reader,
                    topics_index=topics_index,
                )
            )
        except (LeetHubParseError, FileNotFoundError, ValidationError) as error:
            failures.append(ParseFailure(path=change.path, reason=str(error)))
    return ParseOutcome(events=tuple(events), failures=tuple(failures))


def _read_topics(reader: RepositoryReader, ref: str) -> dict[str, tuple[str, ...]]:
    try:
        return parse_topics_index(reader.read_text(ROOT_README, ref))
    except FileNotFoundError:
        return {}


def _build_event(
    solution: SolutionPath,
    *,
    path: str,
    repository: str,
    commit_sha: str,
    occurred_at: datetime,
    source_event_id: str,
    reader: RepositoryReader,
    topics_index: Mapping[str, tuple[str, ...]],
) -> SolutionEvent:
    code = reader.read_text(path, commit_sha)
    header = parse_problem_header(reader.read_text(f"{solution.folder}/README.md", commit_sha))
    matches = header.number == solution.number and header.slug == solution.slug
    if not matches:
        raise LeetHubParseError(
            f"folder {solution.folder} does not match problem {header.number}-{header.slug}"
        )
    return SolutionEvent(
        source=SOURCE,
        source_event_id=source_event_id,
        occurred_at=occurred_at,
        problem=Problem(
            number=header.number,
            slug=header.slug,
            title=header.title,
            url=header.url,
            difficulty=header.difficulty,
            topics=topics_index.get(solution.folder, ()),
        ),
        submission=Submission(language=solution.language, code=code),
        provenance=Provenance(repository=repository, commit_sha=commit_sha, path=path),
    )
