import json
import logging
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from devpulse import __version__
from devpulse.ingestion.github.push import InvalidPush, parse_push
from devpulse.ingestion.github.signature import verify_signature
from devpulse.service.settings import Settings

logger = logging.getLogger("devpulse.webhook")


@dataclass(frozen=True)
class Delivery:
    """A verified webhook delivery that is worth processing."""

    delivery_id: str
    event: str
    payload: dict[str, Any]


class Receipt(StrEnum):
    STORED = "stored"
    DUPLICATE = "duplicate"


class EventSink(Protocol):
    def accept(self, delivery: Delivery) -> Receipt:
        """Take responsibility for a delivery. Raise if it cannot be stored.

        A delivery that was accepted before returns DUPLICATE.
        """
        ...


class LoggingSink:
    def accept(self, delivery: Delivery) -> Receipt:
        logger.info("accepted %s delivery %s", delivery.event, delivery.delivery_id)
        return Receipt.STORED


def _reply(status_code: int, status: str, **extra: str) -> JSONResponse:
    return JSONResponse({"status": status, **extra}, status_code=status_code)


def create_app(settings: Settings, sink: EventSink | None = None) -> FastAPI:
    sink = sink or LoggingSink()
    secret = settings.github_webhook_secret.get_secret_value().encode()
    app = FastAPI(title="DevPulse", version=__version__)
    app.state.sink = sink

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.post("/webhooks/github")
    async def github_webhook(request: Request) -> JSONResponse:
        declared = request.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > settings.max_body_bytes:
            return _reply(413, "too_large")
        body = await request.body()
        if len(body) > settings.max_body_bytes:
            return _reply(413, "too_large")
        signature = request.headers.get("x-hub-signature-256")
        if not verify_signature(secret, body, signature):
            logger.warning("rejected a delivery with an invalid signature")
            return _reply(401, "invalid_signature")
        delivery_id = request.headers.get("x-github-delivery")
        event = request.headers.get("x-github-event")
        if not delivery_id or not event:
            return _reply(400, "missing_headers")
        if event == "ping":
            return _reply(200, "pong", delivery=delivery_id)
        if event != "push":
            return _reply(202, "ignored", reason="event", delivery=delivery_id)
        try:
            payload = json.loads(body)
        except ValueError:
            return _reply(400, "invalid_json")
        if not isinstance(payload, dict):
            return _reply(400, "invalid_json")
        try:
            summary = parse_push(payload)
        except InvalidPush:
            logger.warning("delivery %s is not a usable push event", delivery_id)
            return _reply(400, "invalid_push")
        if summary is None:
            return _reply(202, "ignored", reason="nothing_to_process", delivery=delivery_id)
        if settings.github_repository and summary.repository != settings.github_repository:
            return _reply(202, "ignored", reason="repository", delivery=delivery_id)
        if not summary.changes:
            return _reply(202, "ignored", reason="no_file_changes", delivery=delivery_id)
        try:
            receipt = await run_in_threadpool(sink.accept, Delivery(delivery_id, event, payload))
        except Exception:
            logger.exception("could not accept delivery %s", delivery_id)
            return _reply(503, "unavailable", delivery=delivery_id)
        status = "accepted" if receipt is Receipt.STORED else "duplicate"
        return _reply(202, status, delivery=delivery_id)

    return app
