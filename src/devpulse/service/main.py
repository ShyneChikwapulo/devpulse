import logging

from fastapi import FastAPI

from devpulse.service.app import create_app
from devpulse.service.settings import Settings


def application() -> FastAPI:
    """Build the app from the environment. Run with uvicorn's --factory option."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    return create_app(Settings())
