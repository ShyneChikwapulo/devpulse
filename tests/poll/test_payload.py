from datetime import UTC, datetime

from devpulse.ingestion.github.push import parse_push
from devpulse.poll.history import ChangedFile
from devpulse.poll.runner import build_push_payload, commit_entry

REPOSITORY = "owner/solutions"
FIRST = "1" * 40
SECOND = "2" * 40
THIRD = "3" * 40
WHEN = datetime(2026, 12, 9, 10, 0, tzinfo=UTC)


def test_a_commit_entry_lists_its_files_by_kind() -> None:
    entry = commit_entry(
        FIRST,
        WHEN,
        [ChangedFile("a", "added"), ChangedFile("b", "modified"), ChangedFile("c", "removed")],
    )
    assert entry == {
        "id": FIRST,
        "timestamp": "2026-12-09T10:00:00+00:00",
        "added": ["a"],
        "modified": ["b"],
        "removed": ["c"],
    }


def test_a_built_payload_is_a_push_that_devpulse_can_read() -> None:
    entries = [
        commit_entry(FIRST, WHEN, [ChangedFile("README.md", "added")]),
        commit_entry(SECOND, WHEN, [ChangedFile("0009/code.cs", "added")]),
        commit_entry(THIRD, WHEN, [ChangedFile("README.md", "modified")]),
    ]
    payload = build_push_payload(REPOSITORY, "main", "0" * 40, entries)
    assert (payload["before"], payload["after"]) == ("0" * 40, THIRD)
    assert payload["head_commit"]["id"] == THIRD
    summary = parse_push(payload)
    assert summary is not None
    assert summary.repository == REPOSITORY
    assert summary.commit_sha == THIRD
    assert summary.commit_count == 3
    assert summary.occurred_at == WHEN
    assert len(summary.changes) == 2


def test_a_payload_keeps_the_branch_it_was_built_for() -> None:
    payload = build_push_payload(REPOSITORY, "trunk", "0" * 40, [commit_entry(FIRST, WHEN, [])])
    assert payload["ref"] == "refs/heads/trunk"
    assert payload["repository"]["default_branch"] == "trunk"
