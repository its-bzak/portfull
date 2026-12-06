"""Tests for the schema in models.py that need no database.

The DDL is compiled for SQL Server without connecting, which needs neither a
server nor the ODBC driver.
"""

import re
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import Column, Enum, String, Table
from sqlalchemy.dialects import mssql
from sqlalchemy.schema import CreateIndex, CreateTable

import models

SQL_SERVER = mssql.dialect()
TABLES = models.Base.metadata.tables
RENDER_JS = Path(__file__).resolve().parents[2] / "web" / "render.js"


def compile_type(column: Column) -> str:
    return str(column.type.compile(dialect=SQL_SERVER))


def compile_ddl(table: Table) -> str:
    statements = [CreateTable(table)] + [CreateIndex(index) for index in table.indexes]
    return "\n".join(str(statement.compile(dialect=SQL_SERVER)) for statement in statements)


def test_schema_has_the_mvp_tables() -> None:
    assert set(TABLES) == {
        "projects",
        "repositories",
        "activity_events",
        "webhook_deliveries",
        "milestones",
        "progress_notes",
        "next_steps",
    }


def test_text_columns_are_nvarchar() -> None:
    # Text from GitHub (titles, names) must keep its non-ASCII characters.
    # Coded columns (Enum) are the exception: short ASCII codes with a CHECK.
    text_columns = [
        column
        for table in TABLES.values()
        for column in table.columns
        if isinstance(column.type, String) and not isinstance(column.type, Enum)
    ]
    assert text_columns, "expected some text columns"
    for column in text_columns:
        assert compile_type(column).startswith("NVARCHAR("), f"{column.table.name}.{column.name}"


def test_unbounded_text_is_nvarchar_max_not_ntext() -> None:
    assert compile_type(TABLES["progress_notes"].c.body) == "NVARCHAR(max)"


def test_timestamps_are_datetimeoffset() -> None:
    timestamp_columns = [
        column
        for table in TABLES.values()
        for column in table.columns
        if isinstance(column.type, models.UtcDateTime)
    ]
    assert {f"{column.table.name}.{column.name}" for column in timestamp_columns} >= {
        "activity_events.occurred_at",
        "webhook_deliveries.received_at",
        "progress_notes.created_at",
    }
    for column in timestamp_columns:
        assert compile_type(column) == "DATETIMEOFFSET", f"{column.table.name}.{column.name}"


def test_delivery_id_is_a_uniqueidentifier_primary_key() -> None:
    column = TABLES["webhook_deliveries"].c.delivery_id

    assert column.primary_key
    assert compile_type(column) == "UNIQUEIDENTIFIER"


@pytest.mark.parametrize(
    ("table_name", "expected"),
    [
        ("projects", "CONSTRAINT pk_projects PRIMARY KEY (id)"),
        ("projects", "CONSTRAINT uq_projects_slug UNIQUE (slug)"),
        ("projects", "CONSTRAINT ck_projects_status CHECK (status IN ('on_track', 'needs_attention', 'paused'))"),
        ("repositories", "CONSTRAINT uq_repositories_github_id UNIQUE (github_id)"),
        ("repositories", "CONSTRAINT ck_repositories_checks_state CHECK"),
        (
            "repositories",
            "CONSTRAINT fk_repositories_project_id_projects FOREIGN KEY(project_id) "
            "REFERENCES projects (id) ON DELETE CASCADE",
        ),
        ("activity_events", "CONSTRAINT uq_activity_events_repository_id_source_key UNIQUE (repository_id, source_key)"),
        ("activity_events", "CONSTRAINT ck_activity_events_kind CHECK"),
        ("activity_events", "CREATE INDEX ix_activity_events_repository_id_occurred_at"),
        ("webhook_deliveries", "CONSTRAINT pk_webhook_deliveries PRIMARY KEY (delivery_id)"),
        ("milestones", "CONSTRAINT ck_milestones_state CHECK"),
        ("milestones", "CREATE INDEX ix_milestones_project_id"),
    ],
)
def test_constraints_and_indexes_have_predictable_names(table_name: str, expected: str) -> None:
    assert expected in compile_ddl(TABLES[table_name])


def test_every_constraint_is_named() -> None:
    # An unnamed constraint compiles without "CONSTRAINT <name>", and SQL
    # Server would then make up a random name for it.
    for table in TABLES.values():
        ddl = str(CreateTable(table).compile(dialect=SQL_SERVER))
        constraint_count = sum(ddl.count(keyword) for keyword in ("PRIMARY KEY", "UNIQUE (", "FOREIGN KEY", "CHECK ("))
        assert ddl.count("CONSTRAINT ") == constraint_count, table.name


def test_unknown_code_is_rejected_before_reaching_the_database() -> None:
    to_database = TABLES["projects"].c.status.type.bind_processor(SQL_SERVER)

    assert to_database("on_track") == "on_track"
    with pytest.raises(LookupError):
        to_database("finished")


def keys_of_render_js_object(name: str) -> set[str]:
    """Return the keys of the top-level `const <name> = { ... };` in web/render.js."""
    source = RENDER_JS.read_text(encoding="utf-8")
    match = re.search(rf"^const {name} = \{{\n(.*?)\n\}};", source, re.DOTALL | re.MULTILINE)
    assert match, f"const {name} not found in {RENDER_JS}"
    return set(re.findall(r"^ {4}(\w+):", match.group(1), re.MULTILINE))


@pytest.mark.parametrize(
    ("codes", "render_js_object"),
    [
        (models.PROJECT_STATUSES, "PROJECT_STATUSES"),
        (models.CHECKS_STATES, "CHECK_STATES"),
        (models.MILESTONE_STATES, "MILESTONE_STATE_TEXT"),
        (models.ACTIVITY_KINDS, "ACTIVITY_KINDS"),
    ],
)
def test_codes_match_what_the_status_page_renders(codes: tuple[str, ...], render_js_object: str) -> None:
    # The page maps each code to a label or icon; a code it doesn't know would
    # render as a fallback, so the two lists must stay in step.
    assert set(codes) == keys_of_render_js_object(render_js_object)


class TestUtcDateTime:
    def test_rejects_naive_datetimes(self) -> None:
        with pytest.raises(ValueError, match="timezone-aware"):
            models.UtcDateTime().process_bind_param(datetime(2026, 12, 6, 12, 0), SQL_SERVER)

    def test_converts_other_offsets_to_utc(self) -> None:
        # A commit time as GitHub sends it, with the author's local offset.
        eastern = timezone(timedelta(hours=-5))

        stored = models.UtcDateTime().process_bind_param(datetime(2026, 12, 6, 7, 30, tzinfo=eastern), SQL_SERVER)

        assert stored is not None
        assert stored.tzinfo is UTC
        assert stored.replace(tzinfo=None) == datetime(2026, 12, 6, 12, 30)

    def test_passes_none_through(self) -> None:
        assert models.UtcDateTime().process_bind_param(None, SQL_SERVER) is None
        assert models.UtcDateTime().process_result_value(None, SQL_SERVER) is None

    def test_reads_back_aware_utc(self) -> None:
        from_database = datetime(2026, 12, 6, 12, 30, tzinfo=timezone(timedelta(0)))

        read = models.UtcDateTime().process_result_value(from_database, SQL_SERVER)

        assert read is not None
        assert read.tzinfo is UTC
        assert read == from_database

    def test_reads_a_value_without_offset_as_utc(self) -> None:
        read = models.UtcDateTime().process_result_value(datetime(2026, 12, 6, 12, 30), SQL_SERVER)

        assert read == datetime(2026, 12, 6, 12, 30, tzinfo=UTC)
