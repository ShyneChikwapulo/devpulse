import json
from collections.abc import Mapping
from typing import Any

import httpx
from fastapi.testclient import TestClient

from devpulse.ingestion.github.signature import sign
from devpulse.service.app import Delivery, Receipt

SECRET = "test-secret-with-enough-length"


class RecordingSink:
    def __init__(self) -> None:
        self.deliveries: list[Delivery] = []

    def accept(self, delivery: Delivery) -> Receipt:
        self.deliveries.append(delivery)
        return Receipt.STORED


class FailingSink:
    def accept(self, delivery: Delivery) -> Receipt:
        raise RuntimeError("database down")


class DuplicateSink:
    def accept(self, delivery: Delivery) -> Receipt:
        return Receipt.DUPLICATE


def encode(payload: Mapping[str, Any]) -> bytes:
    return json.dumps(payload).encode()


def deliver(
    client: TestClient,
    body: bytes,
    *,
    event: str | None = "push",
    delivery_id: str | None = "delivery-1",
    secret: str | None = SECRET,
    signature: str | None = None,
) -> httpx.Response:
    """Post a webhook delivery. By default it is signed correctly with SECRET."""
    headers = {"Content-Type": "application/json"}
    if event is not None:
        headers["X-GitHub-Event"] = event
    if delivery_id is not None:
        headers["X-GitHub-Delivery"] = delivery_id
    if signature is None and secret is not None:
        signature = sign(secret.encode(), body)
    if signature is not None:
        headers["X-Hub-Signature-256"] = signature
    response: httpx.Response = client.post("/webhooks/github", content=body, headers=headers)
    return response
