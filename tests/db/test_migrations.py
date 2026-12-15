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


def test_the_jobs_migration_creates_the_queue_table(engine: Engine) -> None:
    inspector = inspect(engine)
    columns = {column["name"]: column for column in inspector.get_columns("jobs")}
    assert set(columns) == {
        "id",
        "owner_id",
        "kind",
        "payload",
        "dedupe_key",
        "status",
        "attempts",
        "max_attempts",
        "run_after",
        "locked_at",
        "locked_by",
        "last_error",
        "created_at",
        "updated_at",
        "finished_at",
    }
    assert columns["dedupe_key"]["nullable"]
    assert not columns["kind"]["nullable"]
    assert inspector.get_pk_constraint("jobs")["constrained_columns"] == ["id"]
    uniques = [unique["column_names"] for unique in inspector.get_unique_constraints("jobs")]
    assert ["kind", "dedupe_key"] in uniques
    assert "ix_jobs_ready" in {index["name"] for index in inspector.get_indexes("jobs")}


def test_the_jobs_migration_can_be_reversed_on_its_own(engine: Engine, database_url: str) -> None:
    downgrade(database_url, "0001")
    try:
        names = inspect(engine).get_table_names()
        assert "jobs" not in names
        assert TABLE in names
    finally:
        upgrade(database_url)
    assert "jobs" in inspect(engine).get_table_names()


def test_the_posts_migration_creates_the_posts_table(engine: Engine) -> None:
    inspector = inspect(engine)
    columns = {column["name"]: column for column in inspector.get_columns("posts")}
    assert set(columns) == {
        "id",
        "owner_id",
        "problem_key",
        "status",
        "content_hash",
        "revision",
        "source_occurred_at",
        "event",
        "created_at",
        "updated_at",
    }
    assert not any(column["nullable"] for column in columns.values())
    uniques = [unique["column_names"] for unique in inspector.get_unique_constraints("posts")]
    assert ["owner_id", "problem_key"] in uniques
    assert "ix_posts_owner_status" in {index["name"] for index in inspector.get_indexes("posts")}


def test_the_posts_migration_can_be_reversed_on_its_own(engine: Engine, database_url: str) -> None:
    downgrade(database_url, "0002")
    try:
        names = inspect(engine).get_table_names()
        assert "posts" not in names
        assert "jobs" in names
    finally:
        upgrade(database_url)
    assert "posts" in inspect(engine).get_table_names()


def test_the_analyses_migration_creates_the_table(engine: Engine) -> None:
    inspector = inspect(engine)
    columns = {column["name"]: column for column in inspector.get_columns("analyses")}
    assert set(columns) == {
        "id",
        "owner_id",
        "post_id",
        "revision",
        "outcome",
        "result",
        "reasons",
        "provider",
        "model",
        "prompt_version",
        "usage",
        "created_at",
    }
    assert columns["result"]["nullable"]
    assert columns["usage"]["nullable"]
    assert not columns["reasons"]["nullable"]
    keys = inspector.get_foreign_keys("analyses")
    assert [(key["constrained_columns"], key["referred_table"]) for key in keys] == [
        (["post_id"], "posts")
    ]
    indexes = {index["name"] for index in inspector.get_indexes("analyses")}
    assert "ix_analyses_post_revision" in indexes


def test_the_analyses_migration_can_be_reversed_on_its_own(
    engine: Engine, database_url: str
) -> None:
    downgrade(database_url, "0003")
    try:
        names = inspect(engine).get_table_names()
        assert "analyses" not in names
        assert "posts" in names
    finally:
        upgrade(database_url)
    assert "analyses" in inspect(engine).get_table_names()


def test_the_skipped_status_migration_converts_skipped_posts_when_reversed(
    engine: Engine, database_url: str
) -> None:
    from sqlalchemy import text

    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO posts (owner_id, problem_key, content_hash, source_occurred_at,"
                " event, status) VALUES ('o', 'k', 'h', now(), '{}'::jsonb, 'skipped')"
            )
        )
    downgrade(database_url, "0004")
    try:
        with engine.begin() as connection:
            status = connection.execute(text("SELECT status FROM posts")).scalar_one()
            assert status == "needs_review"
            refused = False
            try:
                connection.execute(text("UPDATE posts SET status = 'skipped'"))
            except Exception:
                refused = True
            assert refused
    finally:
        upgrade(database_url)
    with engine.begin() as connection:
        connection.execute(text("UPDATE posts SET status = 'skipped'"))


def test_the_publications_migration_creates_both_tables(engine: Engine) -> None:
    inspector = inspect(engine)
    publications = {column["name"] for column in inspector.get_columns("publications")}
    assert publications == {
        "id",
        "owner_id",
        "repository",
        "base_branch",
        "branch",
        "status",
        "title",
        "body",
        "pr_number",
        "pr_url",
        "opened_at",
        "finished_at",
        "created_at",
        "updated_at",
    }
    posts = {column["name"]: column for column in inspector.get_columns("publication_posts")}
    assert set(posts) == {"publication_id", "post_id", "revision", "analysis_id", "event", "result"}
    assert not any(column["nullable"] for column in posts.values())
    keys = inspector.get_foreign_keys("publication_posts")
    assert sorted(key["referred_table"] for key in keys) == ["analyses", "posts", "publications"]
    uniques = [item["column_names"] for item in inspector.get_unique_constraints("publications")]
    assert ["owner_id", "repository", "branch"] in uniques


def test_the_publications_migration_can_be_reversed_on_its_own(
    engine: Engine, database_url: str
) -> None:
    downgrade(database_url, "0005")
    try:
        names = inspect(engine).get_table_names()
        assert "publications" not in names
        assert "publication_posts" not in names
        assert "posts" in names
    finally:
        upgrade(database_url)
    assert "publication_posts" in inspect(engine).get_table_names()


def test_the_cursors_migration_creates_the_table(engine: Engine) -> None:
    inspector = inspect(engine)
    columns = {column["name"]: column for column in inspector.get_columns("repository_cursors")}
    assert set(columns) == {"owner_id", "repository", "branch", "last_sha", "updated_at"}
    assert not any(column["nullable"] for column in columns.values())
    key = inspector.get_pk_constraint("repository_cursors")
    assert key["constrained_columns"] == ["owner_id", "repository"]


def test_the_cursors_migration_can_be_reversed_on_its_own(
    engine: Engine, database_url: str
) -> None:
    downgrade(database_url, "0006")
    try:
        names = inspect(engine).get_table_names()
        assert "repository_cursors" not in names
        assert "publications" in names
    finally:
        upgrade(database_url)
    assert "repository_cursors" in inspect(engine).get_table_names()


def test_the_deliveries_migration_creates_the_table(engine: Engine) -> None:
    inspector = inspect(engine)
    columns = {column["name"]: column for column in inspector.get_columns("linkedin_deliveries")}
    assert set(columns) == {
        "id",
        "owner_id",
        "post_id",
        "publication_id",
        "status",
        "attempts",
        "create_started_at",
        "sent_at",
        "post_urn",
        "last_error",
        "created_at",
        "updated_at",
    }
    for name in ("create_started_at", "sent_at", "post_urn", "last_error"):
        assert columns[name]["nullable"]
    assert not columns["status"]["nullable"]
    keys = inspector.get_foreign_keys("linkedin_deliveries")
    assert sorted(key["referred_table"] for key in keys) == ["posts", "publications"]
    uniques = [
        item["column_names"] for item in inspector.get_unique_constraints("linkedin_deliveries")
    ]
    assert ["owner_id", "post_id"] in uniques


def test_the_deliveries_migration_can_be_reversed_on_its_own(
    engine: Engine, database_url: str
) -> None:
    downgrade(database_url, "0007")
    try:
        names = inspect(engine).get_table_names()
        assert "linkedin_deliveries" not in names
        assert "repository_cursors" in names
    finally:
        upgrade(database_url)
    assert "linkedin_deliveries" in inspect(engine).get_table_names()
