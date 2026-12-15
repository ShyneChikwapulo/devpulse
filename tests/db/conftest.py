import os
from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from devpulse.db.engine import create_db_engine, session_factory
from devpulse.db.migrate import upgrade

VARIABLE = "DEVPULSE_TEST_DATABASE_URL"


@pytest.fixture(scope="session")
def database_url() -> str:
    url = os.environ.get(VARIABLE)
    if not url:
        pytest.skip(f"set {VARIABLE} to run the database tests")
    name = make_url(url).database or ""
    if not name.endswith("_test"):
        raise RuntimeError(f"{VARIABLE} must name a database ending in _test, not {name!r}")
    return url


@pytest.fixture(scope="session")
def engine(database_url: str) -> Iterator[Engine]:
    """A migrated, empty test database. The public schema is dropped first."""
    engine = create_db_engine(database_url)
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))
    upgrade(database_url)
    yield engine
    engine.dispose()


@pytest.fixture
def sessions(engine: Engine) -> sessionmaker[Session]:
    with engine.begin() as connection:
        connection.execute(
            text(
                "TRUNCATE webhook_deliveries, jobs, posts, analyses, "
                "publications, publication_posts, repository_cursors, linkedin_deliveries"
            )
        )
    return session_factory(engine)
