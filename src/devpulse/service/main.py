import logging

from fastapi import FastAPI

from devpulse.db.engine import create_db_engine, session_factory
from devpulse.service.app import EventSink, LoggingSink, create_app
from devpulse.service.settings import Settings
from devpulse.service.sinks import DatabaseSink

logger = logging.getLogger("devpulse.service")


def build_sink(settings: Settings) -> EventSink:
    """Store deliveries in the database when one is configured, otherwise only log them."""
    if settings.database_url is None:
        logger.warning("no database is configured, so deliveries are only logged")
        return LoggingSink()
    engine = create_db_engine(settings.database_url.get_secret_value())
    return DatabaseSink(session_factory(engine), settings.owner_id)


def application() -> FastAPI:
    """Build the app from the environment. Run with uvicorn's --factory option."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = Settings()
    return create_app(settings, build_sink(settings))
