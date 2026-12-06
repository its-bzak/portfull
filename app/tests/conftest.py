import json
import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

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

# Trimmed webhook payloads shaped like GitHub's documented examples. They use
# the placeholder repository octo-org/website (ID 9000000000101), which no real
# repository will have, and no personal data.
PAYLOADS_DIR = Path(__file__).resolve().parent / "payloads"


@pytest.fixture
def load_payload() -> Callable[[str], dict[str, Any]]:
    """Return a loader for app/tests/payloads/<name>.json.

    Each call reads the file again, so a test can change its copy freely.
    """

    def load(name: str) -> dict[str, Any]:
        return json.loads((PAYLOADS_DIR / f"{name}.json").read_text(encoding="utf-8"))

    return load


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


@pytest.fixture
def app_session(session: Session, monkeypatch: pytest.MonkeyPatch) -> Session:
    """The rolled-back session, handed to app code that calls database.get_session().

    The webhook route and the CLI commands commit and close their session. On
    this one a commit only releases a savepoint, so the test still rolls
    everything back. Objects loaded before the call are detached after it:
    keep their IDs, or query again.
    """
    monkeypatch.setattr(database, "get_session", lambda: session)
    return session
