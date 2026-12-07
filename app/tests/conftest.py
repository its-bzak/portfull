import json
import os
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterator
from email.message import Message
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
import github_api
from github_api import API_BASE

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


# --------------------------------------------------------------- GitHub's API


@pytest.fixture(autouse=True)
def github_is_unreachable(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests never reach GitHub: a request through the real opener fails the test.

    The `github` fixture replaces the opener with recorded responses.
    """

    def refuse(request: urllib.request.Request, **_: Any) -> None:
        raise AssertionError(f"A test tried to reach GitHub: {urllib.parse.urlsplit(request.full_url).path}")

    monkeypatch.setattr(github_api, "_default_opener", lambda: refuse)


class _RecordedResponse:
    def __init__(self, body: Any) -> None:
        self._raw = json.dumps(body).encode("utf-8")
        self.headers = Message()

    def read(self) -> bytes:
        return self._raw

    def __enter__(self) -> "_RecordedResponse":
        return self

    def __exit__(self, *exc_info: object) -> None:
        pass


class FakeGitHub:
    """GitHub's REST API for octo-org/website, answered from the recorded rest_*.json responses.

    routes maps a path to its JSON body; a test can change it, or put an
    HTTPError in errors[path]. requests lists what was asked.
    """

    def __init__(self, load_payload: Callable[[str], Any]) -> None:
        issues = load_payload("rest_issues")
        base = "/repos/octo-org/website"
        self.routes: dict[str, Any] = {
            base: load_payload("rest_repository"),
            f"{base}/issues": issues,
            f"{base}/issues?labels": [issue for issue in issues if issue["number"] == 3],
            f"{base}/pulls": load_payload("rest_pulls"),
            f"{base}/actions/runs": load_payload("rest_workflow_runs"),
            f"{base}/issues/3/comments": load_payload("rest_issue_comments"),
        }
        self.errors: dict[str, Exception] = {}
        self.requests: list[urllib.request.Request] = []

    def __call__(self, request: urllib.request.Request, *, timeout: float) -> _RecordedResponse:
        self.requests.append(request)
        url = urllib.parse.urlsplit(request.full_url)
        path = url.path.lower()  # GitHub matches owner and repository names in any case
        if path in self.errors:
            raise self.errors[path]
        # The client-updates issues are the issues list filtered by label.
        route = f"{path}?labels" if "labels" in urllib.parse.parse_qs(url.query) else path
        if route not in self.routes:
            raise urllib.error.HTTPError(request.full_url, 404, "Not Found", Message(), None)
        return _RecordedResponse(self.routes[route])

    def not_found(self, path: str) -> None:
        self.errors[path] = urllib.error.HTTPError(API_BASE + path.lstrip("/"), 404, "Not Found", Message(), None)


@pytest.fixture
def github(load_payload: Callable[[str], Any], monkeypatch: pytest.MonkeyPatch) -> FakeGitHub:
    """GitHub's API answered from recordings, for code that builds its own GitHubClient (the CLI)."""
    fake = FakeGitHub(load_payload)
    monkeypatch.setattr(github_api, "_default_opener", lambda: fake)
    return fake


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
