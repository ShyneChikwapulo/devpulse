from collections.abc import Mapping
from typing import Any

from devpulse.ingestion.github.push import parse_push
from devpulse.ingestion.leethub.builder import ParseOutcome, RepositoryReader, events_from_changes


def events_from_push(
    payload: Mapping[str, Any], *, delivery_id: str, reader: RepositoryReader
) -> ParseOutcome | None:
    """Turn a GitHub push event for a LeetHub repository into SolutionEvents.

    Returns None for pushes that carry nothing to process, such as other branches. Files are
    read at the pushed commit. The delivery id becomes the source event id.
    """
    summary = parse_push(payload)
    if summary is None:
        return None
    return events_from_changes(
        summary.changes,
        repository=summary.repository,
        commit_sha=summary.commit_sha,
        occurred_at=summary.occurred_at,
        source_event_id=delivery_id,
        reader=reader,
    )
