"""Tests for `flask list-activity`, `flask remove-activity` and moderation.py."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from click.testing import Result
from sqlalchemy.orm import Session

import database
import models
from app import app
from moderation import MAX_HOURS, ModerationError, describe, list_activity, printable, remove_activity
from seed import PLAYGROUND_PROJECT_SLUG, seed_playground_project

# GitHub repository IDs that real repositories won't have for a long time.
TEST_GITHUB_ID = 9_000_000_000_301
OTHER_GITHUB_ID = 9_000_000_000_302
# Far above any ID the dev database will reach.
UNKNOWN_ID = 9_000_000_000_000_000


def run(*args: str) -> Result:
    return app.test_cli_runner().invoke(args=list(args))


# ------------------------------------------------------ printing titles


@pytest.mark.parametrize(
    ("title", "shown"),
    [
        ("\x1b[2J", "\\x1b[2J"),  # clears the screen
        ("\x9b2J", "\\x9b2J"),  # the same, as a single C1 control
        ("one\rtwo\nthree\tfour", "one\\rtwo\\nthree\\tfour"),
        ("\x00\x07", "\\x00\\x07"),
        ("‮evil.exe", "\\u202eevil.exe"),  # reverses how the line reads
        ("a​b", "a\\u200bb"),  # zero-width space
    ],
)
def test_printable_shows_control_and_format_characters_as_escapes(title: str, shown: str) -> None:
    assert printable(title) == shown


def test_printable_keeps_ordinary_text() -> None:
    title = 'Added to the list: Café "menu" 🎂 — 日本語 \\x1b'
    assert printable(title) == title


def test_describe_gives_id_time_kind_and_a_printable_title() -> None:
    event = models.ActivityEvent(
        id=42,
        kind="item_added",
        title="Added to the list: Hi\x1b[2J",
        occurred_at=datetime(2026, 12, 6, 14, 3, 59, tzinfo=UTC),
    )

    line = describe(event)

    assert line.split() == ["42", "2026-12-06", "14:03", "UTC", "item_added", "Added", "to", "the", "list:", "Hi\\x1b[2J"]
    assert "\x1b" not in line


# ------------------------------------------------------ without a database


class TestRefusedBeforeTheDatabase:
    @pytest.fixture(autouse=True)
    def database_must_not_be_touched(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def fail() -> None:
            raise AssertionError("the command touched the database")

        monkeypatch.setattr(database, "get_engine", fail)

    def test_remove_activity_needs_an_id(self) -> None:
        result = run("remove-activity")

        assert result.exit_code == 2  # click's usage error
        assert "Missing argument 'ID...'" in result.output

    @pytest.mark.parametrize("event_id", ["0", "-3", "abc", "1.5"])
    def test_ids_must_be_positive_whole_numbers(self, event_id: str) -> None:
        result = run("remove-activity", "7", event_id)

        assert result.exit_code == 2

    @pytest.mark.parametrize("hours", ["0", "-1", str(MAX_HOURS + 1), "soon"])
    def test_hours_must_be_in_range(self, hours: str) -> None:
        result = run("list-activity", "--hours", hours)

        assert result.exit_code == 2
        assert "--hours" in result.output


@pytest.fixture
def fresh_engine_cache() -> Iterator[None]:
    # get_engine() is cached; a test that changes DATABASE_URL must clear it.
    database.get_engine.cache_clear()
    yield
    database.get_engine.cache_clear()


@pytest.mark.usefixtures("fresh_engine_cache")
@pytest.mark.parametrize("command", [["list-activity"], ["remove-activity", "7"]])
def test_without_database_url_explains_what_to_do(monkeypatch: pytest.MonkeyPatch, command: list[str]) -> None:
    monkeypatch.setenv("DATABASE_URL", " ")

    result = run(*command)

    assert result.exit_code == 1
    assert "DATABASE_URL is not set" in result.output
    assert "Traceback" not in result.output


# ---------------------------------------------------------- with the database


def add_repository(session: Session, github_id: int) -> models.Repository:
    """A new project with one connected repository, in the rolled-back session."""
    project = models.Project(slug=f"test-{uuid4().hex[:12]}", name="Test project", status="on_track")
    repository = models.Repository(
        project=project, github_id=github_id, full_name="octo-org/website", display_name="Website"
    )
    session.add(repository)
    session.flush()
    return repository


def add_event(session: Session, repository: models.Repository, title: str, hours_ago: float) -> int:
    event = models.ActivityEvent(
        repository=repository,
        kind="item_added",
        title=title,
        occurred_at=datetime.now(UTC) - timedelta(hours=hours_ago),
        source_key=f"test:{uuid4()}",
    )
    session.add(event)
    session.flush()
    return event.id


def exists(session: Session, event_id: int) -> bool:
    return session.get(models.ActivityEvent, event_id) is not None


@pytest.fixture
def repository(app_session: Session) -> models.Repository:
    return add_repository(app_session, TEST_GITHUB_ID)


@pytest.mark.database
def test_list_activity_shows_the_projects_window_newest_first(
    app_session: Session, repository: models.Repository
) -> None:
    older = add_event(app_session, repository, "Older", hours_ago=5)
    newer = add_event(app_session, repository, "Newer", hours_ago=1)
    day_old = add_event(app_session, repository, "Over a day old", hours_ago=25)
    elsewhere = add_event(app_session, add_repository(app_session, OTHER_GITHUB_ID), "Another project", hours_ago=1)

    last_day = [event.id for event in list_activity(app_session, repository.project.slug, hours=24)]
    last_two_days = [event.id for event in list_activity(app_session, repository.project.slug, hours=48)]

    assert last_day == [newer, older]
    assert last_two_days == [newer, older, day_old]
    assert elsewhere not in last_two_days


@pytest.mark.database
def test_list_activity_refuses_an_unknown_project(app_session: Session) -> None:
    with pytest.raises(ModerationError, match='There is no project "no-such-project"'):
        list_activity(app_session, "no-such-project", hours=24)

    result = run("list-activity", "--project", "no-such-project")

    assert result.exit_code == 1
    assert 'There is no project "no-such-project"' in result.output
    assert "Traceback" not in result.output


@pytest.mark.database
def test_list_activity_command_prints_ids_and_harmless_titles(
    app_session: Session, repository: models.Repository
) -> None:
    slug = repository.project.slug
    event_id = add_event(app_session, repository, "Added to the list: Hi\x1b[2J\x1b]0;pwned\x07", hours_ago=1)

    result = run("list-activity", "--project", slug, "--hours", "2")

    assert result.exit_code == 0, result.output
    assert f'Activity on "{slug}" in the last 2 hours, newest first:' in result.output
    assert str(event_id) in result.output
    assert "Hi\\x1b[2J\\x1b]0;pwned\\x07" in result.output
    assert "\x1b" not in result.output
    assert "\x07" not in result.output


@pytest.mark.database
def test_list_activity_command_says_when_there_is_nothing(app_session: Session, repository: models.Repository) -> None:
    slug = repository.project.slug
    add_event(app_session, repository, "Too old", hours_ago=2)

    result = run("list-activity", "--project", slug, "--hours", "1")

    assert result.exit_code == 0, result.output
    assert result.output == f'No activity on "{slug}" in the last hour.\n'


@pytest.mark.database
def test_list_activity_command_looks_at_the_playground_by_default(app_session: Session) -> None:
    seed_playground_project(app_session)  # no-op if the developer's database already has it
    app_session.flush()

    result = run("list-activity")

    assert result.exit_code == 0, result.output
    assert f'on "{PLAYGROUND_PROJECT_SLUG}" in the last 24 hours' in result.output


@pytest.mark.database
def test_remove_activity_deletes_only_the_given_ids(app_session: Session, repository: models.Repository) -> None:
    unwanted = add_event(app_session, repository, "Added to the list: something rude", hours_ago=1)
    resolved = add_event(app_session, repository, "Resolved: something rude", hours_ago=1)
    kept = add_event(app_session, repository, "Added to the list: Hello", hours_ago=1)

    result = run("remove-activity", str(unwanted), str(resolved), str(unwanted))

    assert result.exit_code == 0, result.output
    assert result.output.startswith("Removed 2 items:\n")
    assert "Added to the list: something rude" in result.output
    assert "Resolved: something rude" in result.output
    assert "until they reload or reconnect" in result.output
    assert not exists(app_session, unwanted)
    assert not exists(app_session, resolved)
    assert exists(app_session, kept)


@pytest.mark.database
def test_remove_activity_names_unknown_ids_and_removes_nothing(
    app_session: Session, repository: models.Repository
) -> None:
    known = add_event(app_session, repository, "Added to the list: Hello", hours_ago=1)
    # Only releases a savepoint (the test still rolls back). Without it, the
    # failing command's rollback would also undo this setup.
    app_session.commit()

    with pytest.raises(ModerationError, match=f"No activity has the ID {UNKNOWN_ID}; nothing was removed"):
        remove_activity(app_session, [known, UNKNOWN_ID])
    assert exists(app_session, known)  # not even deleted in the session
    result = run("remove-activity", str(known), str(UNKNOWN_ID))

    assert result.exit_code == 1
    assert f"No activity has the ID {UNKNOWN_ID}; nothing was removed." in result.output
    assert "Traceback" not in result.output
    assert exists(app_session, known)
