from datetime import UTC, datetime

import pytest

from devpulse.ingestion.github.push import InvalidPush, PushSummary, parse_push
from devpulse.ingestion.leethub.builder import FileChange
from tests.ingestion.github.payloads import (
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

STAMP = "2026-10-17T19:30:26+02:00"


def test_a_solution_push_is_summarised() -> None:
    payload = push([commit(SHA_SOLUTION, STAMP, added=[SOLUTION])], before=SHA_README)
    assert parse_push(payload) == PushSummary(
        repository=REPOSITORY,
        commit_sha=SHA_SOLUTION,
        occurred_at=datetime(2026, 10, 17, 17, 30, 26, tzinfo=UTC),
        changes=(FileChange(SOLUTION, "added"),),
        commit_count=1,
    )


def test_an_empty_resubmission_commit_has_no_changes() -> None:
    payload = push([commit(SHA_RESUBMISSION, STAMP)], before=SHA_TOPICS)
    summary = parse_push(payload)
    assert summary is not None
    assert summary.changes == ()
    assert summary.commit_sha == SHA_RESUBMISSION


def test_a_push_to_another_branch_is_ignored() -> None:
    payload = push([commit(SHA_SOLUTION, STAMP, added=[SOLUTION])], ref="refs/heads/draft")
    assert parse_push(payload) is None


def test_a_tag_push_is_ignored() -> None:
    payload = push([commit(SHA_SOLUTION, STAMP, added=[SOLUTION])], ref="refs/tags/v1")
    assert parse_push(payload) is None


def test_a_deleted_branch_is_ignored() -> None:
    assert parse_push(push([], deleted=True)) is None


def test_a_push_without_commits_is_ignored() -> None:
    assert parse_push(push([])) is None


def test_the_default_branch_does_not_have_to_be_main() -> None:
    payload = push(
        [commit(SHA_SOLUTION, STAMP, added=[SOLUTION])],
        ref="refs/heads/trunk",
        default_branch="trunk",
    )
    assert parse_push(payload) is not None


def test_added_then_modified_in_one_push_is_still_added() -> None:
    commits = [
        commit(SHA_README, STAMP, added=[SOLUTION]),
        commit(SHA_SOLUTION, STAMP, modified=[SOLUTION]),
    ]
    summary = parse_push(push(commits))
    assert summary is not None
    assert summary.changes == (FileChange(SOLUTION, "added"),)


def test_added_then_removed_in_one_push_leaves_nothing() -> None:
    commits = [
        commit(SHA_README, STAMP, added=[SOLUTION]),
        commit(SHA_SOLUTION, STAMP, removed=[SOLUTION]),
    ]
    summary = parse_push(push(commits))
    assert summary is not None
    assert summary.changes == ()


def test_removed_then_added_in_one_push_is_a_modification() -> None:
    commits = [
        commit(SHA_README, STAMP, removed=[SOLUTION]),
        commit(SHA_SOLUTION, STAMP, added=[SOLUTION]),
    ]
    summary = parse_push(push(commits))
    assert summary is not None
    assert summary.changes == (FileChange(SOLUTION, "modified"),)


def test_several_commits_combine_into_one_change_per_path() -> None:
    commits = [
        commit(SHA_README, STAMP, added=["0009-palindrome-number/README.md"]),
        commit(SHA_SOLUTION, STAMP, added=[SOLUTION]),
        commit(SHA_TOPICS, STAMP, modified=[ROOT_README]),
        commit(SHA_RESUBMISSION, STAMP, modified=[ROOT_README]),
    ]
    summary = parse_push(push(commits))
    assert summary is not None
    assert summary.commit_count == 4
    assert summary.commit_sha == SHA_RESUBMISSION
    assert summary.changes == (
        FileChange("0009-palindrome-number/README.md", "added"),
        FileChange(SOLUTION, "added"),
        FileChange(ROOT_README, "modified"),
    )


def test_unknown_fields_are_ignored() -> None:
    payload = push([commit(SHA_SOLUTION, STAMP, added=[SOLUTION])])
    payload["sender"] = {"login": "someone", "surprise": [1, 2, 3]}
    assert parse_push(payload) is not None


def test_a_payload_without_a_ref_is_invalid() -> None:
    payload = push([commit(SHA_SOLUTION, STAMP, added=[SOLUTION])])
    del payload["ref"]
    with pytest.raises(InvalidPush):
        parse_push(payload)


def test_a_malformed_after_hash_is_invalid() -> None:
    payload = push([commit(SHA_SOLUTION, STAMP, added=[SOLUTION])])
    payload["after"] = "abc"
    with pytest.raises(InvalidPush):
        parse_push(payload)


def test_a_commit_timestamp_without_an_offset_is_invalid() -> None:
    payload = push([commit(SHA_SOLUTION, "2026-10-17T19:30:26", added=[SOLUTION])])
    with pytest.raises(InvalidPush):
        parse_push(payload)


def test_something_that_is_not_a_push_event_is_invalid() -> None:
    with pytest.raises(InvalidPush):
        parse_push({"zen": "Keep it logically awesome.", "hook_id": 1})
