from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from devpulse.db.models import WebhookDelivery
from devpulse.service.app import create_app
from devpulse.service.settings import Settings
from devpulse.service.sinks import DatabaseSink
from tests.ingestion.github.payloads import SHA_README, SHA_SOLUTION, SOLUTION, commit, push
from tests.service.support import SECRET, deliver, encode

STAMP = "2026-10-17T19:30:26+02:00"


@pytest.fixture
def client(
    sessions: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> TestClient:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("DEVPULSE_GITHUB_REPOSITORY", raising=False)
    settings = Settings(github_webhook_secret=SecretStr(SECRET))
    return TestClient(create_app(settings, DatabaseSink(sessions, "owner-1")))


def row_count(sessions: sessionmaker[Session]) -> int:
    with sessions() as session:
        return session.scalar(select(func.count()).select_from(WebhookDelivery)) or 0


def solution_push() -> dict[str, object]:
    return push([commit(SHA_SOLUTION, STAMP, added=[SOLUTION])], before=SHA_README)


def test_a_signed_push_is_stored_and_a_redelivery_is_recognised(
    client: TestClient, sessions: sessionmaker[Session]
) -> None:
    body = encode(solution_push())
    assert deliver(client, body, delivery_id="real-1").json()["status"] == "accepted"
    assert row_count(sessions) == 1
    again = deliver(client, body, delivery_id="real-1")
    assert again.status_code == 202
    assert again.json() == {"status": "duplicate", "delivery": "real-1"}
    assert row_count(sessions) == 1


def test_a_stored_delivery_keeps_the_whole_payload(
    client: TestClient, sessions: sessionmaker[Session]
) -> None:
    payload = solution_push()
    deliver(client, encode(payload), delivery_id="real-2")
    with sessions() as session:
        row = session.get(WebhookDelivery, "real-2")
    assert row is not None
    assert row.event == "push"
    assert row.owner_id == "owner-1"
    assert row.payload == payload


def test_a_badly_signed_delivery_stores_nothing(
    client: TestClient, sessions: sessionmaker[Session]
) -> None:
    response = deliver(client, encode(solution_push()), signature="sha256=" + "0" * 64)
    assert response.status_code == 401
    assert row_count(sessions) == 0


def test_a_push_with_nothing_to_process_stores_nothing(
    client: TestClient, sessions: sessionmaker[Session]
) -> None:
    other_branch = push([commit(SHA_SOLUTION, STAMP, added=[SOLUTION])], ref="refs/heads/draft")
    response = deliver(client, encode(other_branch))
    assert response.json()["status"] == "ignored"
    assert row_count(sessions) == 0
