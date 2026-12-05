"""SQL Server connection for Portfull.

The engine is created lazily, on first use, so the app and its tests still run
on machines with no database configured (for example, an interviewer viewing
the sample-data status page).
"""

import os
from functools import cache

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import ArgumentError

SETUP_HINT = "See docs/setup.md to configure the local database."


class DatabaseConfigError(RuntimeError):
    """DATABASE_URL is missing or unusable."""


def get_database_url() -> str:
    """Return the SQLAlchemy URL from the DATABASE_URL environment variable."""
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise DatabaseConfigError(f"DATABASE_URL is not set. {SETUP_HINT}")
    return url


@cache
def get_engine() -> Engine:
    """Return the shared engine, creating it on first call.

    SQLAlchemy engines open connections lazily, so this does not contact the
    server; the first query does.
    """
    try:
        return create_engine(get_database_url(), pool_pre_ping=True)
    except ArgumentError as error:
        # Never include the URL itself in the message: it contains the password.
        raise DatabaseConfigError(
            f"DATABASE_URL is not a valid SQLAlchemy URL. {SETUP_HINT}"
        ) from error


def check_connection() -> None:
    """Run SELECT 1 against the database; raises if the server can't be reached."""
    with get_engine().connect() as connection:
        connection.execute(text("SELECT 1")).scalar_one()
