"""Tests for the Alembic migrations in migrations/.

Most tests render the migrations as SQL in Alembic's offline mode, which needs
the SQL Server dialect but no server, credentials or ODBC driver.
"""

import io
import sys
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine
from sqlalchemy.dialects import mssql
from sqlalchemy.schema import CreateTable

import models

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"


def alembic_config(**config_kwargs: object) -> Config:
    """Alembic's config for running commands inside the test process."""
    # configure_logger=False: env.py would otherwise send logging to pytest's
    # captured stderr, which is closed after the test.
    return Config(ALEMBIC_INI, attributes={"configure_logger": False}, **config_kwargs)


@pytest.fixture
def offline_sql_server(monkeypatch: pytest.MonkeyPatch) -> None:
    # A URL with only a dialect: offline mode never connects.
    monkeypatch.setenv("DATABASE_URL", "mssql+pyodbc://")
    # Prove the driver isn't needed: importing pyodbc now raises ImportError.
    monkeypatch.setitem(sys.modules, "pyodbc", None)


def render_migration_sql(command_name: str, revision: str) -> str:
    output = io.StringIO()
    getattr(command, command_name)(alembic_config(output_buffer=output), revision, sql=True)
    return output.getvalue()


def check_constraints_in_models() -> list[str]:
    """Every CHECK constraint the models define, as SQL Server DDL."""
    clauses = []
    for table in models.Base.metadata.sorted_tables:
        ddl = str(CreateTable(table).compile(dialect=mssql.dialect()))
        clauses += [
            line.strip().rstrip(",").strip()
            for line in ddl.splitlines()
            if line.strip().startswith("CONSTRAINT ck_")
        ]
    return clauses


def test_migrations_have_a_single_head() -> None:
    # Two heads mean two migrations were written on the same parent (usually
    # on two branches); Alembic won't upgrade until they're merged.
    heads = ScriptDirectory.from_config(alembic_config()).get_heads()

    assert len(heads) == 1, f"multiple heads: {heads}"


@pytest.mark.usefixtures("offline_sql_server")
def test_upgrade_creates_every_table() -> None:
    sql = render_migration_sql("upgrade", "head")

    for table_name in models.Base.metadata.tables:
        assert f"CREATE TABLE {table_name} (" in sql


@pytest.mark.usefixtures("offline_sql_server")
def test_upgrade_creates_the_check_constraints_the_models_define() -> None:
    # Autogenerate can't compare CHECK constraints, so a value added to a coded
    # column in models.py but not in a migration would go unnoticed without this.
    sql = render_migration_sql("upgrade", "head")
    expected = check_constraints_in_models()

    assert expected, "expected the models to define CHECK constraints"
    for clause in expected:
        assert clause in sql


@pytest.mark.usefixtures("offline_sql_server")
def test_downgrade_drops_every_table() -> None:
    sql = render_migration_sql("downgrade", "head:base")

    for table_name in models.Base.metadata.tables:
        assert f"DROP TABLE {table_name};" in sql


@pytest.mark.database
def test_database_schema_matches_the_models(database_engine: Engine) -> None:
    # The same comparison `alembic check` runs: an empty diff means the
    # migrations create exactly what models.py describes (types, nullability,
    # keys, indexes).
    with database_engine.connect() as connection:
        differences = compare_metadata(MigrationContext.configure(connection), models.Base.metadata)

    assert differences == []
