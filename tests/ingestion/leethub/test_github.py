from datetime import UTC, datetime
from pathlib import Path

import pytest

from devpulse.ingestion.leethub.builder import ParseOutcome
from devpulse.ingestion.leethub.github import events_from_push
from tests.ingestion.github.payloads import (
    PROBLEM_README,
    REPOSITORY,
    ROOT_README,
    SHA_README,
    SHA_RESUBMISSION,
    SHA_SOLUTION,
    SHA_TOPICS,
    SOLUTION,
    commit,
    push,
)


class FakeReader:
    def __init__(self, files: dict[str, str]) -> None:
        self.files = files
        self.reads: list[tuple[str, str]] = []

    def read_text(self, path: str, ref: str) -> str:
        self.reads.append((path, ref))
        try:
            return self.files[path]
        except KeyError:
            raise FileNotFoundError(path) from None


@pytest.fixture
def files(fixtures_dir: Path) -> dict[str, str]:
    root = fixtures_dir / "leethub"
    folder = root / "0009-palindrome-number"
    return {
        ROOT_README: (root / "root-README.md").read_text(encoding="utf-8"),
        PROBLEM_README: (folder / "README.md").read_text(encoding="utf-8"),
        SOLUTION: (folder / "0009-palindrome-number.cs").read_text(encoding="utf-8"),
    }


def test_a_solution_push_becomes_an_event_that_has_no_topics_yet(files: dict[str, str]) -> None:
    files[ROOT_README] = "# leetcode-solutions\n"
    payload = push(
        [commit(SHA_SOLUTION, "2026-10-17T19:30:26+02:00", added=[SOLUTION])], before=SHA_README
    )
    outcome = events_from_push(payload, delivery_id="delivery-1", reader=FakeReader(files))
    assert outcome is not None
    assert outcome.failures == ()
    (event,) = outcome.events
    assert event.source == "leethub-github"
    assert event.source_event_id == "delivery-1"
    assert event.occurred_at == datetime(2026, 10, 17, 17, 30, 26, tzinfo=UTC)
    assert event.provenance.repository == REPOSITORY
    assert event.provenance.commit_sha == SHA_SOLUTION
    assert event.provenance.path == SOLUTION
    assert event.problem.number == 9
    assert event.problem.title == "Palindrome Number"
    assert event.problem.topics == ()
    assert event.submission.language == "csharp"


def test_one_push_holding_the_whole_leethub_sequence_has_the_topics(
    files: dict[str, str],
) -> None:
    stamp = "2026-10-17T19:30:27+02:00"
    commits = [
        commit(SHA_README, stamp, added=[PROBLEM_README]),
        commit(SHA_SOLUTION, stamp, added=[SOLUTION]),
        commit(SHA_TOPICS, stamp, modified=[ROOT_README]),
    ]
    outcome = events_from_push(push(commits), delivery_id="d", reader=FakeReader(files))
    assert outcome is not None
    (event,) = outcome.events
    assert event.problem.topics == ("Math",)
    assert event.provenance.commit_sha == SHA_TOPICS


def test_files_are_read_at_the_pushed_commit(files: dict[str, str]) -> None:
    reader = FakeReader(files)
    payload = push([commit(SHA_SOLUTION, "2026-10-17T19:30:26+02:00", added=[SOLUTION])])
    events_from_push(payload, delivery_id="d", reader=reader)
    assert reader.reads
    assert {ref for _, ref in reader.reads} == {SHA_SOLUTION}


def test_pushes_that_change_no_solution_produce_nothing(files: dict[str, str]) -> None:
    stamp = "2026-10-17T19:30:27+02:00"
    reader = FakeReader(files)
    topics_only = push([commit(SHA_TOPICS, stamp, modified=[ROOT_README])])
    resubmission = push([commit(SHA_RESUBMISSION, stamp)])
    nothing = ParseOutcome(events=(), failures=())
    assert events_from_push(topics_only, delivery_id="d", reader=reader) == nothing
    assert events_from_push(resubmission, delivery_id="d", reader=reader) == nothing
    assert reader.reads == []


def test_a_push_to_another_branch_is_not_processed(files: dict[str, str]) -> None:
    payload = push(
        [commit(SHA_SOLUTION, "2026-10-17T19:30:26+02:00", added=[SOLUTION])],
        ref="refs/heads/draft",
    )
    assert events_from_push(payload, delivery_id="d", reader=FakeReader(files)) is None
