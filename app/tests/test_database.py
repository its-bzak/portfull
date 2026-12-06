"""Tests for the database connection module.

The unit tests never build a real mssql+pyodbc engine: loading pyodbc needs
unixODBC on macOS and Linux, and these tests must pass on any machine.
"""

import importlib
import os
from collections.abc import Iterator

import pytest

import database


@pytest.fixture(autouse=True)
def fresh_engine_cache() -> Iterator[None]:
    database.get_engine.cache_clear()
    yield
    database.get_engine.cache_clear()


def test_missing_database_url_raises_config_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)

    with pytest.raises(database.DatabaseConfigError, match="DATABASE_URL is not set"):
        database.get_engine()


def test_blank_database_url_raises_config_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "   ")

    with pytest.raises(database.DatabaseConfigError, match="DATABASE_URL is not set"):
        database.get_engine()


def test_unparseable_url_raises_config_error_without_leaking_it(monkeypatch: pytest.MonkeyPatch) -> None:
    # A typo'd URL (missing ":" after the scheme) that still contains a password.
    monkeypatch.setenv("DATABASE_URL", "mssql+pyodbc//sa:Secret123@localhost/portfull")

    with pytest.raises(database.DatabaseConfigError, match="not a valid SQLAlchemy URL") as error:
        database.get_engine()

    assert "Secret123" not in str(error.value)


def test_get_session_without_database_url_raises_config_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)

    with pytest.raises(database.DatabaseConfigError, match="DATABASE_URL is not set"):
        database.get_session()


def test_importing_module_needs_no_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    # The engine is created lazily, so the app can start without a database.
    monkeypatch.delenv("DATABASE_URL", raising=False)

    importlib.reload(database)


@pytest.mark.database
@pytest.mark.skipif(
    not os.environ.get("DATABASE_URL", "").strip(),
    reason="DATABASE_URL is not set; start SQL Server as described in docs/setup.md",
)
def test_check_connection_runs_select_1() -> None:
    database.check_connection()
