import logging
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from devpulse import __version__
from devpulse.service.app import Delivery, LoggingSink
from tests.ingestion.github.payloads import (
    REPOSITORY,
    SHA_README,
    SHA_RESUBMISSION,
    SHA_SOLUTION,
    SOLUTION,
    commit,
    push,
)
from tests.service.support import (
    SECRET,
    DuplicateSink,
    FailingSink,
    RecordingSink,
    deliver,
    encode,
)

MakeClient = Callable[..., TestClient]
STAMP = "2026-10-17T19:30:26+02:00"


def solution_push() -> dict[str, Any]:
    return push([commit(SHA_SOLUTION, STAMP, added=[SOLUTION])], before=SHA_README)


def test_health_reports_the_version(make_client: MakeClient) -> None:
    response = make_client().get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": __version__}


def test_a_signed_ping_is_answered(make_client: MakeClient, sink: RecordingSink) -> None:
    response = deliver(make_client(), encode({"zen": "Keep it logically awesome."}), event="ping")
    assert response.status_code == 200
    assert response.json() == {"status": "pong", "delivery": "delivery-1"}
    assert sink.deliveries == []


def test_a_signed_push_is_accepted_and_handed_on(
    make_client: MakeClient, sink: RecordingSink
) -> None:
    payload = solution_push()
    response = deliver(make_client(), encode(payload))
    assert response.status_code == 202
    assert response.json() == {"status": "accepted", "delivery": "delivery-1"}
    assert sink.deliveries == [Delivery("delivery-1", "push", payload)]


@pytest.mark.parametrize(
    "bad",
    [{"signature": "sha256=" + "0" * 64}, {"signature": "not-a-signature"}, {"secret": None}],
    ids=["wrong-digest", "wrong-format", "missing"],
)
def test_an_unsigned_or_badly_signed_delivery_is_rejected(
    make_client: MakeClient, sink: RecordingSink, bad: dict[str, Any]
) -> None:
    response = deliver(make_client(), encode(solution_push()), **bad)
    assert response.status_code == 401
    assert response.json() == {"status": "invalid_signature"}
    assert sink.deliveries == []


def test_a_signature_made_with_another_secret_is_rejected(
    make_client: MakeClient, sink: RecordingSink
) -> None:
    response = deliver(make_client(), encode(solution_push()), secret="another-secret-entirely")
    assert response.status_code == 401
    assert sink.deliveries == []


@pytest.mark.parametrize(
    ("payload", "event", "reason"),
    [
        (
            push([commit(SHA_SOLUTION, STAMP, added=[SOLUTION])], ref="refs/heads/draft"),
            "push",
            "nothing_to_process",
        ),
        (push([commit(SHA_RESUBMISSION, STAMP)]), "push", "no_file_changes"),
        ({"action": "opened"}, "issues", "event"),
    ],
    ids=["other-branch", "empty-resubmission", "other-event"],
)
def test_deliveries_with_nothing_to_process_are_acknowledged_and_dropped(
    make_client: MakeClient,
    sink: RecordingSink,
    payload: dict[str, Any],
    event: str,
    reason: str,
) -> None:
    response = deliver(make_client(), encode(payload), event=event)
    assert response.status_code == 202
    assert response.json() == {"status": "ignored", "reason": reason, "delivery": "delivery-1"}
    assert sink.deliveries == []


def test_a_push_from_the_configured_repository_is_accepted(
    make_client: MakeClient, sink: RecordingSink
) -> None:
    response = deliver(make_client(github_repository=REPOSITORY), encode(solution_push()))
    assert response.json()["status"] == "accepted"
    assert len(sink.deliveries) == 1


def test_a_push_from_another_repository_is_dropped(
    make_client: MakeClient, sink: RecordingSink
) -> None:
    response = deliver(make_client(github_repository="someone/else"), encode(solution_push()))
    assert response.status_code == 202
    assert response.json()["reason"] == "repository"
    assert sink.deliveries == []


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        (b"not json at all", "invalid_json"),
        (b"[1, 2, 3]", "invalid_json"),
        (encode({"ref": "refs/heads/main"}), "invalid_push"),
    ],
    ids=["not-json", "not-an-object", "not-a-push"],
)
def test_malformed_payloads_are_rejected(
    make_client: MakeClient, sink: RecordingSink, body: bytes, reason: str
) -> None:
    response = deliver(make_client(), body)
    assert response.status_code == 400
    assert response.json() == {"status": reason}
    assert sink.deliveries == []


@pytest.mark.parametrize("missing", [{"delivery_id": None}, {"event": None}])
def test_a_signed_delivery_without_its_headers_is_rejected(
    make_client: MakeClient, missing: dict[str, Any]
) -> None:
    response = deliver(make_client(), encode(solution_push()), **missing)
    assert response.status_code == 400
    assert response.json() == {"status": "missing_headers"}


def test_an_oversized_body_is_refused(make_client: MakeClient, sink: RecordingSink) -> None:
    response = deliver(make_client(max_body_bytes="50"), encode(solution_push()))
    assert response.status_code == 413
    assert sink.deliveries == []


def test_a_failing_sink_gives_a_retryable_error(
    make_client: MakeClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="devpulse.webhook")
    response = deliver(make_client(sink_override=FailingSink()), encode(solution_push()))
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable", "delivery": "delivery-1"}
    assert "could not accept delivery delivery-1" in caplog.text


def test_the_secret_never_reaches_the_logs(
    make_client: MakeClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="devpulse.webhook")
    client = make_client(sink_override=LoggingSink())
    deliver(client, encode(solution_push()))
    deliver(client, encode(solution_push()), signature="sha256=" + "0" * 64)
    assert "accepted push delivery delivery-1" in caplog.text
    assert "invalid signature" in caplog.text
    assert SECRET not in caplog.text


def test_the_default_sink_logs_the_delivery(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="devpulse.webhook")
    LoggingSink().accept(Delivery("delivery-9", "push", solution_push()))
    assert "delivery-9" in caplog.text


def test_a_redelivered_delivery_is_acknowledged_as_a_duplicate(make_client: MakeClient) -> None:
    response = deliver(make_client(sink_override=DuplicateSink()), encode(solution_push()))
    assert response.status_code == 202
    assert response.json() == {"status": "duplicate", "delivery": "delivery-1"}
