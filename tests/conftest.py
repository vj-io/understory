"""A throwaway Postgres database for tests that need one. They are skipped, loudly, when no server answers."""
import os

import psycopg
import pytest

ADMIN = os.environ.get("TEST_DATABASE_ADMIN_URL", "postgresql://understory:understory@localhost:5432/understory")
NAME = f"understory_test_{os.getpid()}"
os.environ["DATABASE_URL"] = ADMIN.rsplit("/", 1)[0].replace("postgresql://", "postgresql+psycopg://") + "/" + NAME
for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL"):      # tests never reach a model, whatever the shell
    os.environ.pop(name, None)

from understory.config import Settings, settings  # noqa: E402

Settings.model_config["env_file"] = None      # or .env holds. An empty variable would not do: it is ignored.
settings()                                    # cached now, so that no test can fix another database for the rest


@pytest.fixture(scope="session")
def database():
    try:
        admin = psycopg.connect(ADMIN, autocommit=True, connect_timeout=3)
    except psycopg.OperationalError:
        pytest.skip("no Postgres: run `docker compose up -d db`")
    admin.execute(f"CREATE DATABASE {NAME}")
    with psycopg.connect(ADMIN.rsplit("/", 1)[0] + "/" + NAME) as c, open("src/understory/db/schema.sql") as fh:
        c.execute(fh.read())
    yield
    from understory.db import store
    store.engine().dispose()
    admin.execute(f"DROP DATABASE {NAME} WITH (FORCE)")
    admin.close()


@pytest.fixture
def db(database):
    from sqlalchemy import text

    from understory.db import store
    # An engine made while DATABASE_URL was unset points at the developer's own database: never empty that one.
    assert store.engine().url.database == NAME, f"refusing to empty {store.engine().url.database}"
    with store.tx() as c:
        c.execute(text("TRUNCATE cohorts, blobs, precedents, llm_calls, tool_calls, live_runs, jobs CASCADE"))
    return store
