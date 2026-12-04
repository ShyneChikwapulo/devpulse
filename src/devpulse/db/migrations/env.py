import os

from alembic import context
from sqlalchemy import engine_from_config, pool

from devpulse.db.models import Base

config = context.config
target_metadata = Base.metadata


def _configuration() -> dict[str, str]:
    section = dict(config.get_section(config.config_ini_section, {}) or {})
    if not section.get("sqlalchemy.url"):
        url = os.environ.get("DEVPULSE_DATABASE_URL")
        if not url:
            raise RuntimeError("set DEVPULSE_DATABASE_URL to the database to migrate")
        section["sqlalchemy.url"] = url
    return section


def run_migrations_online() -> None:
    engine = engine_from_config(_configuration(), prefix="sqlalchemy.", poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    raise RuntimeError("offline migrations are not supported")
run_migrations_online()
