from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine, inspect

from devpulse.db.migrate import downgrade, upgrade
from devpulse.db.models import Base

TABLE = "webhook_deliveries"


def test_the_migration_creates_the_deliveries_table(engine: Engine) -> None:
    inspector = inspect(engine)
    assert TABLE in inspector.get_table_names()
    columns = {column["name"]: column for column in inspector.get_columns(TABLE)}
    assert set(columns) == {"delivery_id", "owner_id", "event", "payload", "received_at"}
    assert not any(column["nullable"] for column in columns.values())
    assert inspector.get_pk_constraint(TABLE)["constrained_columns"] == ["delivery_id"]


def test_the_models_match_the_migrations(engine: Engine) -> None:
    with engine.connect() as connection:
        context = MigrationContext.configure(connection)
        assert compare_metadata(context, Base.metadata) == []


def test_the_migration_can_be_reversed_and_applied_again(engine: Engine, database_url: str) -> None:
    downgrade(database_url, "base")
    try:
        assert TABLE not in inspect(engine).get_table_names()
    finally:
        upgrade(database_url)
    assert TABLE in inspect(engine).get_table_names()
