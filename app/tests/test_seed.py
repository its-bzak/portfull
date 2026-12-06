"""Tests for the seeds (seed.py) and the `flask seed-demo` and `flask seed-playground` commands."""

import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

import database
from app import app
from models import Project
from seed import (
    DEMO_MILESTONES,
    DEMO_NEXT_STEPS,
    DEMO_PROJECT_SLUG,
    PLAYGROUND_NEXT_STEPS,
    PLAYGROUND_PROJECT_SLUG,
    seed_demo_project,
    seed_playground_project,
)

APP_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture
def fresh_engine_cache() -> Iterator[None]:
    # get_engine() is cached, so a test that changes DATABASE_URL must clear
    # it; otherwise the command would reuse an engine for the real database.
    database.get_engine.cache_clear()
    yield
    database.get_engine.cache_clear()


def test_the_app_starts_without_a_database_or_the_odbc_driver() -> None:
    # pyodbc needs an ODBC driver manager (unixODBC on macOS and Linux), so
    # importing the app must not load it, and the status page must work with
    # no DATABASE_URL: the page loads, and the API says there's no database,
    # so the page shows its sample data. Importing database code is fine: only
    # get_engine() loads pyodbc. A fresh interpreter, because this test
    # process may have loaded pyodbc already.
    check = (
        "import sys, app; "
        "client = app.app.test_client(); "
        "page = client.get('/projects/acme-bakery').status_code; "
        "api = client.get('/api/projects/acme-bakery').status_code; "
        "print('pyodbc' in sys.modules, page, api)"
    )
    environment = {name: value for name, value in os.environ.items() if name != "DATABASE_URL"}
    result = subprocess.run(
        [sys.executable, "-c", check], cwd=APP_DIR, env=environment, capture_output=True, text=True, check=True
    )

    assert result.stdout.strip() == "False 200 503"


@pytest.mark.usefixtures("fresh_engine_cache")
@pytest.mark.parametrize("command", ["seed-demo", "seed-playground"])
def test_seed_command_without_database_url_explains_what_to_do(
    monkeypatch: pytest.MonkeyPatch, command: str
) -> None:
    monkeypatch.setenv("DATABASE_URL", " ")

    result = app.test_cli_runner().invoke(args=[command])

    assert result.exit_code == 1
    assert "DATABASE_URL is not set" in result.output
    assert "docs/setup.md" in result.output


@pytest.fixture
def unseeded_session(session: Session) -> Session:
    """The rolled-back session, with any existing demo projects removed first.

    The developer's database may already hold them from running the seed
    commands; deleting them here is undone with the rest of the test.
    """
    session.execute(delete(Project).where(Project.slug.in_([DEMO_PROJECT_SLUG, PLAYGROUND_PROJECT_SLUG])))
    return session


@pytest.mark.database
def test_seed_adds_the_demo_project_with_its_written_progress(unseeded_session: Session) -> None:
    assert seed_demo_project(unseeded_session) is True
    unseeded_session.flush()
    unseeded_session.expire_all()

    project = unseeded_session.scalars(select(Project).where(Project.slug == DEMO_PROJECT_SLUG)).one()
    assert project.name == "Acme Bakery"
    assert project.status == "on_track"
    assert [(milestone.title, milestone.state) for milestone in project.milestones] == DEMO_MILESTONES
    assert [step.title for step in project.next_steps] == DEMO_NEXT_STEPS
    assert [note.author for note in project.progress_notes] == ["Jordan, your developer"]
    assert project.repositories == []  # repositories come from real GitHub repos, not the seed
    assert project.is_playground is False


@pytest.mark.database
def test_seed_adds_the_playground_with_how_to_try_it(unseeded_session: Session) -> None:
    assert seed_playground_project(unseeded_session) is True
    unseeded_session.flush()
    unseeded_session.expire_all()

    project = unseeded_session.scalars(select(Project).where(Project.slug == PLAYGROUND_PROJECT_SLUG)).one()
    assert project.is_playground is True
    assert project.name == "Portfull Playground"
    assert project.status == "on_track"
    assert project.milestones == []  # the page hides the Progress block instead
    assert [step.title for step in project.next_steps] == PLAYGROUND_NEXT_STEPS
    assert [note.author for note in project.progress_notes] == ["Portfull"]
    assert "last 24 hours" in project.progress_notes[0].body
    assert project.repositories == []  # connected with `flask connect-repo --project playground`


@pytest.mark.database
@pytest.mark.parametrize(
    ("seed", "slug"),
    [(seed_demo_project, DEMO_PROJECT_SLUG), (seed_playground_project, PLAYGROUND_PROJECT_SLUG)],
)
def test_seeding_twice_changes_nothing(
    unseeded_session: Session, seed: Callable[[Session], bool], slug: str
) -> None:
    seed(unseeded_session)
    unseeded_session.flush()

    assert seed(unseeded_session) is False
    unseeded_session.flush()

    count = unseeded_session.scalar(select(func.count()).select_from(Project).where(Project.slug == slug))
    assert count == 1


@pytest.mark.database
def test_seed_playground_command_reports_what_it_did(unseeded_session: Session, app_session: Session) -> None:
    runner = app.test_cli_runner()

    first = runner.invoke(args=["seed-playground"])
    second = runner.invoke(args=["seed-playground"])

    assert (first.exit_code, first.output) == (0, 'Added the Playground project ("playground").\n')
    assert (second.exit_code, second.output) == (
        0,
        'The Playground project ("playground") already exists; nothing changed.\n',
    )
    playground = app_session.scalars(select(Project).where(Project.slug == PLAYGROUND_PROJECT_SLUG)).one()
    assert playground.is_playground is True
