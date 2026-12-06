"""Alembic environment for Portfull: runs migrations against DATABASE_URL.

The URL comes from app/database.py, the same place the app reads it. It is
never put into Alembic's config: configparser would fail on a "%" in it, and
Alembic could echo it in its output, password included.
"""

from logging.config import fileConfig

from alembic import context
from alembic.autogenerate.api import AutogenContext
from dotenv import load_dotenv

# app/ is on sys.path through prepend_sys_path in alembic.ini.
from database import get_database_url, get_engine
from models import Base, UtcDateTime

# Load .env the same way `flask run` and the tests do. Variables already set
# in the environment are never overridden.
load_dotenv()

config = context.config

# Tests run Alembic in-process and pass configure_logger=False, so logging
# isn't pointed at pytest's captured output, which closes after each test.
if config.config_file_name is not None and config.attributes.get("configure_logger", True):
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def render_item(type_: str, item: object, autogen_context: AutogenContext) -> str | bool:
    """Write the app's UtcDateTime into migrations as a plain SQLAlchemy type.

    A migration must keep working after models.py changes, so it mustn't
    import app code. The UTC conversion only matters in the app; the column
    is a DATETIMEOFFSET either way.
    """
    if type_ == "type" and isinstance(item, UtcDateTime):
        return "sa.DateTime(timezone=True)"
    return False  # Alembic's default rendering for everything else


def run_migrations_offline() -> None:
    """Write the migration SQL to the output instead of running it (`alembic upgrade head --sql`)."""
    context.configure(
        url=get_database_url(),
        target_metadata=target_metadata,
        render_item=render_item,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run the migrations against the database."""
    with get_engine().connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, render_item=render_item)

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
