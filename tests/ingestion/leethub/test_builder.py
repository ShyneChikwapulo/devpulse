from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path

import pytest

from devpulse.core.code import normalise_code
from devpulse.core.events import Difficulty, Provenance
from devpulse.ingestion.leethub.builder import FileChange, ParseOutcome, events_from_changes

SHA = "0123456789abcdef0123456789abcdef01234567"
REPOSITORY = "ShyneChikwapulo/leetcode-solutions"
OCCURRED_AT = datetime(2026, 10, 17, 17, 30, 26, tzinfo=UTC)
TWO_SUM = "0001-two-sum/0001-two-sum.cs"
PALINDROME = "0009-palindrome-number/0009-palindrome-number.cs"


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
    result = {"README.md": (root / "root-README.md").read_text(encoding="utf-8")}
    for folder in ("0001-two-sum", "0009-palindrome-number"):
        for name in ("README.md", f"{folder}.cs"):
            result[f"{folder}/{name}"] = (root / folder / name).read_text(encoding="utf-8")
    return result


def run(changes: Iterable[FileChange], reader: FakeReader) -> ParseOutcome:
    return events_from_changes(
        changes,
        repository=REPOSITORY,
        commit_sha=SHA,
        occurred_at=OCCURRED_AT,
        source_event_id="delivery-1",
        reader=reader,
    )


def test_an_added_solution_becomes_a_complete_event(files: dict[str, str]) -> None:
    outcome = run([FileChange(TWO_SUM, "added")], FakeReader(files))
    assert outcome.failures == ()
    (event,) = outcome.events
    assert event.source == "leethub-github"
    assert event.source_event_id == "delivery-1"
    assert event.occurred_at == OCCURRED_AT
    assert event.problem.number == 1
    assert event.problem.title == "Two Sum"
    assert event.problem.url == "https://leetcode.com/problems/two-sum"
    assert event.problem.difficulty == Difficulty.EASY
    assert event.problem.topics == ("Array", "Hash Table")
    assert event.submission.language == "csharp"
    assert event.submission.code == normalise_code(files[TWO_SUM])
    assert event.provenance == Provenance(repository=REPOSITORY, commit_sha=SHA, path=TWO_SUM)
    assert event.problem_key == "leetcode:0001:csharp"


def test_every_read_is_pinned_to_the_pushed_commit(files: dict[str, str]) -> None:
    reader = FakeReader(files)
    run([FileChange(TWO_SUM, "modified")], reader)
    assert reader.reads
    assert {ref for _, ref in reader.reads} == {SHA}


def test_other_files_and_removals_are_ignored_without_reading(files: dict[str, str]) -> None:
    reader = FakeReader(files)
    outcome = run(
        [
            FileChange("0001-two-sum/README.md", "modified"),
            FileChange("README.md", "modified"),
            FileChange(TWO_SUM, "removed"),
            FileChange("notes.txt", "added"),
        ],
        reader,
    )
    assert outcome == ParseOutcome(events=(), failures=())
    assert reader.reads == []


def test_a_path_repeated_in_a_push_is_processed_once(files: dict[str, str]) -> None:
    outcome = run(
        [FileChange(TWO_SUM, "added"), FileChange(TWO_SUM, "modified")], FakeReader(files)
    )
    assert len(outcome.events) == 1


def test_several_solutions_keep_their_order(files: dict[str, str]) -> None:
    outcome = run(
        [FileChange(PALINDROME, "added"), FileChange(TWO_SUM, "added")], FakeReader(files)
    )
    assert [event.problem.number for event in outcome.events] == [9, 1]


def test_one_broken_solution_does_not_lose_the_others(files: dict[str, str]) -> None:
    del files["0001-two-sum/README.md"]
    outcome = run(
        [FileChange(TWO_SUM, "added"), FileChange(PALINDROME, "added")], FakeReader(files)
    )
    assert [event.problem.number for event in outcome.events] == [9]
    (failure,) = outcome.failures
    assert failure.path == TWO_SUM
    assert "README.md" in failure.reason


def test_a_folder_that_disagrees_with_its_readme_is_a_failure(files: dict[str, str]) -> None:
    files["0001-two-sum/README.md"] = files["0009-palindrome-number/README.md"]
    outcome = run([FileChange(TWO_SUM, "added")], FakeReader(files))
    assert outcome.events == ()
    assert "does not match" in outcome.failures[0].reason


def test_a_blank_solution_file_is_a_failure(files: dict[str, str]) -> None:
    files[TWO_SUM] = "  \n\n"
    outcome = run([FileChange(TWO_SUM, "added")], FakeReader(files))
    assert outcome.events == ()
    assert outcome.failures[0].path == TWO_SUM
    assert outcome.failures[0].reason


def test_a_missing_root_readme_only_means_no_topics(files: dict[str, str]) -> None:
    del files["README.md"]
    outcome = run([FileChange(TWO_SUM, "added")], FakeReader(files))
    assert outcome.failures == ()
    assert outcome.events[0].problem.topics == ()


def test_a_problem_not_yet_in_the_topics_index_has_no_topics(files: dict[str, str]) -> None:
    files["README.md"] = "# leetcode-solutions\n"
    outcome = run([FileChange(TWO_SUM, "added")], FakeReader(files))
    assert outcome.failures == ()
    assert outcome.events[0].problem.topics == ()
