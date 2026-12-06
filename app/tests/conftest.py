import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from dotenv import load_dotenv
from sqlalchemy import Engine
from sqlalchemy.orm import Session

import database

# Load the developer's .env (if any) the same way `flask run` does, so the
# database integration test can find DATABASE_URL. Variables already set in
# the environment are never overridden.
load_dotenv()

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"


@pytest.fixture(scope="session")
def database_engine() -> Engine:
    """The engine for DATABASE_URL, once its schema is confirmed up to date.

    Skips the test when DATABASE_URL isn't set, so `pytest` passes on machines
    without SQL Server. Fails when the schema is behind the migrations,
    because that's a setup step to fix rather than a reason to skip.
    """
    if not os.environ.get("DATABASE_URL", "").strip():
        pytest.skip("DATABASE_URL is not set; start SQL Server as described in docs/setup.md")

    engine = database.get_engine()
    expected_heads = set(ScriptDirectory.from_config(Config(ALEMBIC_INI)).get_heads())
    with engine.connect() as connection:
        current_heads = set(MigrationContext.configure(connection).get_current_heads())
    if current_heads != expected_heads:
        pytest.fail("The database schema is out of date: run `alembic upgrade head` (see docs/setup.md).")
    return engine


@pytest.fixture
def session(database_engine: Engine) -> Iterator[Session]:
    """A session whose changes are all rolled back when the test ends.

    create_savepoint lets a test call session.begin_nested() to recover from
    an expected IntegrityError and keep going.
    """
    with database_engine.connect() as connection:
        transaction = connection.begin()
        db_session = Session(bind=connection, join_transaction_mode="create_savepoint")
        try:
            yield db_session
        finally:
            db_session.close()
            transaction.rollback()
