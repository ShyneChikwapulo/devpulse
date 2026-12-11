from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from devpulse.core.events import SolutionEvent
from devpulse.db.models import JobStatus, WebhookDelivery
from devpulse.ingestion.github.contents import GitHubContentsReader, GitHubError
from devpulse.jobs.handlers import DeliveryProcessor
from devpulse.jobs.kinds import PROCESS_DELIVERY
from devpulse.jobs.worker import Worker
from devpulse.poll.cursor import get_cursor
from devpulse.poll.history import GitHubHistory
from devpulse.poll.runner import PollError, PollResult, import_folder, poll_repository
from devpulse.service.sinks import DatabaseSink
from tests.db.events import leethub_files
from tests.db.pipeline import ALLOWED, stored_posts
from tests.db.support import all_jobs, run_sql
from tests.ingestion.github.payloads import PROBLEM_README, ROOT_README, SOLUTION
from tests.poll.fake_repo import FakeRepo, history_for

Sessions = sessionmaker[Session]
OWNER = "owner-1"
NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
OLD = NOW - timedelta(hours=1)
SETTLE = timedelta(seconds=120)


def parts(sessions: Sessions) -> tuple[FakeRepo, GitHubHistory, DatabaseSink]:
    fake = FakeRepo(ALLOWED)
    return fake, history_for(fake), DatabaseSink(sessions, OWNER)


def poll(
    sessions: Sessions,
    history: GitHubHistory,
    sink: DatabaseSink,
    *,
    now: datetime = NOW,
    max_commits: int = 50,
    owner_id: str = OWNER,
) -> PollResult:
    return poll_repository(
        sessions,
        history,
        sink,
        owner_id=owner_id,
        repository=ALLOWED,
        now=now,
        settle=SETTLE,
        max_commits=max_commits,
    )


def deliveries(sessions: Sessions) -> list[WebhookDelivery]:
    with sessions() as session:
        return list(session.scalars(select(WebhookDelivery).order_by(WebhookDelivery.delivery_id)))


def cursor_sha(sessions: Sessions, owner_id: str = OWNER) -> str | None:
    with sessions() as session:
        cursor = get_cursor(session, owner_id, ALLOWED)
        return None if cursor is None else cursor.last_sha


def started(sessions: Sessions) -> tuple[FakeRepo, GitHubHistory, DatabaseSink]:
    fake, history, sink = parts(sessions)
    assert poll(sessions, history, sink).outcome == "initialised"
    return fake, history, sink


def test_the_first_poll_starts_at_the_head_and_reads_nothing(sessions: Sessions) -> None:
    fake, history, sink = parts(sessions)
    result = poll(sessions, history, sink)
    assert result.outcome == "initialised"
    assert "import command" in result.lines[0]
    assert cursor_sha(sessions) == fake.head
    assert deliveries(sessions) == []
    assert all_jobs(sessions) == []


def test_new_commits_become_one_push_delivery_and_the_cursor_moves_on(sessions: Sessions) -> None:
    fake, history, sink = started(sessions)
    before = fake.head
    first = fake.add([(PROBLEM_README, "added")], OLD)
    second = fake.add([(SOLUTION, "added")], OLD + timedelta(seconds=1))
    third = fake.add([(ROOT_README, "modified")], OLD + timedelta(seconds=2))
    result = poll(sessions, history, sink)
    assert (result.outcome, result.lines) == (
        "ingested",
        (f"read 3 new commits from {ALLOWED}",),
    )
    (delivery,) = deliveries(sessions)
    assert delivery.event == "push"
    assert delivery.owner_id == OWNER
    assert delivery.delivery_id == f"poll-{ALLOWED.replace('/', '_')}-{before[:12]}-{third[:12]}"
    payload = delivery.payload
    assert (payload["ref"], payload["before"], payload["after"]) == (
        "refs/heads/main",
        before,
        third,
    )
    assert payload["repository"] == {"full_name": ALLOWED, "default_branch": "main"}
    assert [commit["id"] for commit in payload["commits"]] == [first, second, third]
    assert payload["commits"][0]["added"] == [PROBLEM_README]
    assert payload["commits"][2]["modified"] == [ROOT_README]
    assert payload["head_commit"]["id"] == third
    (job,) = all_jobs(sessions)
    assert (job.kind, job.dedupe_key) == (PROCESS_DELIVERY, delivery.delivery_id)
    assert cursor_sha(sessions) == third
    assert poll(sessions, history, sink) == PollResult("unchanged", ())
    assert len(deliveries(sessions)) == 1


def test_commits_younger_than_the_settle_time_wait_for_the_next_run(sessions: Sessions) -> None:
    fake, history, sink = started(sessions)
    old = fake.add([("a.txt", "added")], NOW - timedelta(minutes=10))
    recent = fake.add([("b.txt", "added")], NOW - timedelta(seconds=30))
    result = poll(sessions, history, sink)
    assert result.lines == (f"read 1 new commit from {ALLOWED}",)
    assert cursor_sha(sessions) == old
    assert poll(sessions, history, sink) == PollResult("waiting", ())
    assert cursor_sha(sessions) == old
    later = poll(sessions, history, sink, now=NOW + timedelta(minutes=5))
    assert later.outcome == "ingested"
    assert cursor_sha(sessions) == recent
    assert len(deliveries(sessions)) == 2


def test_a_long_absence_is_worked_off_in_batches_with_distinct_deliveries(
    sessions: Sessions,
) -> None:
    fake, history, sink = started(sessions)
    added = [fake.add([(f"{n}.txt", "added")], OLD + timedelta(seconds=n)) for n in range(5)]
    sizes = []
    for _ in range(3):
        result = poll(sessions, history, sink, max_commits=2)
        sizes.append(result.lines[0].split()[1])
    assert sizes == ["2", "2", "1"]
    assert cursor_sha(sessions) == added[-1]
    assert len({delivery.delivery_id for delivery in deliveries(sessions)}) == 3
    assert poll(sessions, history, sink, max_commits=2).outcome == "unchanged"


def test_reading_a_range_twice_stores_it_once(sessions: Sessions) -> None:
    fake, history, sink = started(sessions)
    before = fake.head
    fake.add([("a.txt", "added")], OLD)
    after = fake.add([("b.txt", "added")], OLD + timedelta(seconds=1))
    poll(sessions, history, sink)
    run_sql(
        sessions,
        "UPDATE repository_cursors SET last_sha = :sha",
        sha=before,
    )
    again = poll(sessions, history, sink)
    assert again.lines == (f"read 2 new commits from {ALLOWED} (already stored)",)
    assert len(deliveries(sessions)) == 1
    assert len(all_jobs(sessions)) == 1
    assert cursor_sha(sessions) == after


def test_a_rewritten_history_restarts_with_a_warning_and_reads_nothing(sessions: Sessions) -> None:
    fake, history, sink = started(sessions)
    fake.add([("a.txt", "added")], OLD)
    fake.rewrite()
    result = poll(sessions, history, sink)
    assert result.outcome == "restarted"
    assert "warning:" in result.lines[0]
    assert "not read" in result.lines[0]
    assert "import command" in result.lines[0]
    assert cursor_sha(sessions) == fake.head
    assert deliveries(sessions) == []
    assert poll(sessions, history, sink) == PollResult("unchanged", ())


def test_a_github_failure_leaves_the_cursor_where_it_was(sessions: Sessions) -> None:
    fake, history, sink = started(sessions)
    before = fake.head
    fake.add([("a.txt", "added")], OLD)
    fake.fail_with = 503
    with pytest.raises(GitHubError, match="503"):
        poll(sessions, history, sink)
    assert cursor_sha(sessions) == before
    assert deliveries(sessions) == []
    fake.fail_with = None
    assert poll(sessions, history, sink).outcome == "ingested"


def test_each_owner_follows_the_repository_separately(sessions: Sessions) -> None:
    fake, history, sink = parts(sessions)
    poll(sessions, history, sink)
    start = fake.head
    fake.add([("a.txt", "added")], OLD)
    other_sink = DatabaseSink(sessions, "owner-2")
    assert poll(sessions, history, other_sink, owner_id="owner-2").outcome == "initialised"
    assert cursor_sha(sessions) == start
    assert cursor_sha(sessions, "owner-2") == fake.head


def test_polled_commits_become_a_post_with_its_topics(
    sessions: Sessions, fixtures_dir: Path
) -> None:
    fake, history, sink = started(sessions)
    fake.contents = leethub_files(fixtures_dir)
    fake.add([(PROBLEM_README, "added")], OLD)
    fake.add([(SOLUTION, "added")], OLD + timedelta(seconds=1))
    fake.add([(ROOT_README, "modified")], OLD + timedelta(seconds=2))
    poll(sessions, history, sink)
    reader = GitHubContentsReader(ALLOWED, client=httpx.Client(transport=httpx.MockTransport(fake)))
    processor = DeliveryProcessor(sessions, lambda repository: reader, allowed_repository=ALLOWED)
    worker = Worker(sessions, {PROCESS_DELIVERY: processor}, worker_id="w1")
    results = worker.run_until_idle()
    assert [result.status for result in results] == [JobStatus.SUCCEEDED]
    (post,) = stored_posts(sessions)
    event = SolutionEvent.model_validate(post.event)
    assert post.problem_key == "leetcode:0009:csharp"
    assert event.problem.title == "Palindrome Number"
    assert event.problem.topics == ("Math",)
    assert event.provenance.commit_sha == fake.head


def test_a_commit_that_changes_no_solution_is_read_and_makes_no_post(
    sessions: Sessions, fixtures_dir: Path
) -> None:
    fake, history, sink = started(sessions)
    fake.contents = leethub_files(fixtures_dir)
    fake.add([(ROOT_README, "modified")], OLD)
    poll(sessions, history, sink)
    reader = GitHubContentsReader(ALLOWED, client=httpx.Client(transport=httpx.MockTransport(fake)))
    processor = DeliveryProcessor(sessions, lambda repository: reader, allowed_repository=ALLOWED)
    results = Worker(sessions, {PROCESS_DELIVERY: processor}, worker_id="w1").run_until_idle()
    assert [result.status for result in results] == [JobStatus.SUCCEEDED]
    assert stored_posts(sessions) == []


def test_an_imported_folder_becomes_a_post_without_touching_the_cursor(
    sessions: Sessions, fixtures_dir: Path
) -> None:
    fake, history, sink = started(sessions)
    fake.contents = leethub_files(fixtures_dir)
    fake.add([("0001-two-sum/README.md", "added")], OLD)
    cursor = cursor_sha(sessions)
    result = import_folder(history, sink, repository=ALLOWED, folder="0001-two-sum", now=NOW)
    assert result.outcome == "imported"
    assert f"queued 0001-two-sum from {ALLOWED} at {fake.head[:10]} for processing" in result.lines
    (delivery,) = deliveries(sessions)
    assert delivery.delivery_id == (
        f"import-{ALLOWED.replace('/', '_')}-0001-two-sum-{fake.head[:12]}"
    )
    commit = delivery.payload["commits"][0]
    assert commit["added"] == ["0001-two-sum/0001-two-sum.cs", "0001-two-sum/README.md"]
    assert commit["timestamp"].startswith("2026-12-10T11:00:00")
    assert delivery.payload["before"] == "0" * 40
    assert cursor_sha(sessions) == cursor
    reader = GitHubContentsReader(ALLOWED, client=httpx.Client(transport=httpx.MockTransport(fake)))
    processor = DeliveryProcessor(sessions, lambda repository: reader, allowed_repository=ALLOWED)
    Worker(sessions, {PROCESS_DELIVERY: processor}, worker_id="w1").run_until_idle()
    (post,) = stored_posts(sessions)
    event = SolutionEvent.model_validate(post.event)
    assert post.problem_key == "leetcode:0001:csharp"
    assert event.problem.topics == ("Array", "Hash Table")


def test_importing_the_same_folder_at_the_same_commit_twice_stores_it_once(
    sessions: Sessions, fixtures_dir: Path
) -> None:
    fake, history, sink = parts(sessions)
    fake.contents = leethub_files(fixtures_dir)
    first = import_folder(history, sink, repository=ALLOWED, folder="0001-two-sum", now=NOW)
    again = import_folder(history, sink, repository=ALLOWED, folder="/0001-two-sum/", now=NOW)
    assert (first.outcome, again.outcome) == ("imported", "duplicate")
    assert "already imported" in again.lines[0]
    assert len(deliveries(sessions)) == 1


@pytest.mark.parametrize("folder", ["", "/", "../secret", "a/../b"])
def test_a_folder_name_that_could_escape_is_refused(sessions: Sessions, folder: str) -> None:
    _, history, sink = parts(sessions)
    with pytest.raises(PollError, match="name of a folder"):
        import_folder(history, sink, repository=ALLOWED, folder=folder, now=NOW)


def test_a_folder_that_does_not_exist_is_an_error(sessions: Sessions) -> None:
    _, history, sink = parts(sessions)
    with pytest.raises(PollError, match="is not a folder with files"):
        import_folder(history, sink, repository=ALLOWED, folder="9999-nothing", now=NOW)
    assert deliveries(sessions) == []


def test_the_cursor_table_starts_empty(sessions: Sessions) -> None:
    with sessions() as session:
        count = session.execute(text("SELECT count(*) FROM repository_cursors")).scalar_one()
    assert count == 0
