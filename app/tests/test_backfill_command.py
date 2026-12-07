"""Tests for `flask backfill`, `connect-repo --backfill` and backfill.store_history().

GitHub's API is answered from the recorded rest_*.json responses (the `github`
fixture in conftest.py); the database is the rolled-back test session.
"""

import urllib.error
from datetime import UTC, datetime
from email.message import Message
from uuid import uuid4

import pytest
from click.testing import Result
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import models
from app import app
from backfill import BackfillPlan, store_history
from conftest import FakeGitHub
from deliveries import record_delivery
from github_api import API_BASE
from github_events import translate_event
from status_page import load_status_page

pytestmark = pytest.mark.database

GITHUB_ID = 9_000_000_000_101  # octo-org/website in the recorded responses
TOKEN = "github_pat_test_0123456789abcdef"  # not a real token
RECORDED_ACTIVITY = 12  # what the recordings translate to (test_backfill.py lists it)
RECORDED_REQUESTS = 6  # the repository, issues, pull requests, runs, labelled issues, one issue's comments


def run(*args: str) -> Result:
    return app.test_cli_runner().invoke(args=list(args))


@pytest.fixture(autouse=True)
def no_token(monkeypatch: pytest.MonkeyPatch) -> None:
    """No GITHUB_TOKEN unless a test sets one, whatever the developer's .env holds."""
    monkeypatch.setenv("GITHUB_TOKEN", "")


@pytest.fixture
def project_slug(app_session: Session) -> str:
    slug = f"test-{uuid4().hex[:12]}"
    app_session.add(models.Project(slug=slug, name="Test project", status="on_track"))
    app_session.flush()
    return slug


@pytest.fixture
def repository_id(app_session: Session, project_slug: str) -> int:
    """octo-org/website, connected to the test project. Returns its row's ID."""
    project = app_session.scalar(select(models.Project).where(models.Project.slug == project_slug))
    repository = models.Repository(
        project=project, github_id=GITHUB_ID, full_name="octo-org/website", display_name="Website"
    )
    app_session.add(repository)
    # Only releases a savepoint (the test still rolls back). Without it, a
    # failing command's rollback would also undo this setup.
    app_session.commit()
    return repository.id


def activity_count(session: Session, repository_id: int) -> int:
    return session.scalar(
        select(func.count()).select_from(models.ActivityEvent).where(models.ActivityEvent.repository_id == repository_id)
    ) or 0


def notes_of(session: Session, project_slug: str) -> list[models.ProgressNote]:
    return list(
        session.scalars(
            select(models.ProgressNote)
            .join(models.Project)
            .where(models.Project.slug == project_slug)
            .order_by(models.ProgressNote.github_comment_id)
        )
    )


def repository_row(session: Session, repository_id: int) -> models.Repository:
    session.expire_all()
    return session.get(models.Repository, repository_id)


# ------------------------------------------------------------ flask backfill


def test_backfill_fills_the_page(app_session: Session, project_slug: str, repository_id: int, github: FakeGitHub) -> None:
    result = run("backfill", "octo-org/website")

    assert result.exit_code == 0, result.output
    assert (
        f"Backfilled octo-org/website: {RECORDED_ACTIVITY} new items (0 already there), "
        "2 updates from the developer, checks passing." in result.output
    )
    assert "Pages already open show it when they reload" in result.output
    page = load_status_page(app_session, project_slug)
    assert page is not None
    assert len(page["activity"]) == RECORDED_ACTIVITY
    assert page["activity"][0]["title"] == "Automated checks passed"
    assert [note["author"] for note in page["notes"]] == ["octocat", "octocat"]
    assert page["repositories"][0]["checks"] == "passing"


def test_running_it_again_adds_nothing(
    app_session: Session, project_slug: str, repository_id: int, github: FakeGitHub
) -> None:
    first = run("backfill", "octo-org/website")
    again = run("backfill", "octo-org/website")

    assert first.exit_code == again.exit_code == 0, again.output
    assert f"0 new items ({RECORDED_ACTIVITY} already there)" in again.output
    assert activity_count(app_session, repository_id) == RECORDED_ACTIVITY
    assert len(notes_of(app_session, project_slug)) == 2


def test_a_webhook_for_a_backfilled_event_adds_nothing(
    app_session: Session, repository_id: int, github: FakeGitHub, load_payload
) -> None:
    run("backfill", "octo-org/website")
    merged = translate_event("pull_request", load_payload("pull_request_closed_merged"), datetime.now(UTC))

    delivery = record_delivery(app_session, uuid4(), "pull_request", merged)

    assert (delivery.status, delivery.stored) == ("stored", [])
    assert activity_count(app_session, repository_id) == RECORDED_ACTIVITY


def test_an_edited_update_is_rewritten_by_the_next_backfill(
    app_session: Session, project_slug: str, repository_id: int, github: FakeGitHub
) -> None:
    run("backfill", "octo-org/website")
    comments = github.routes["/repos/octo-org/website/issues/3/comments"]
    comments[0]["body"] = "/update Menu pages are live, with photos of every cake."

    run("backfill", "octo-org/website")

    notes = notes_of(app_session, project_slug)
    assert [note.body for note in notes if note.github_comment_id == 9000000000502] == [
        "Menu pages are live, with photos of every cake."
    ]
    assert len(notes) == 2


def test_a_renamed_repository_is_found_by_its_github_id(
    app_session: Session, repository_id: int, github: FakeGitHub
) -> None:
    repository_row(app_session, repository_id).full_name = "octo-org/old-website"
    app_session.commit()

    result = run("backfill", "octo-org/website")

    assert result.exit_code == 0, result.output
    assert activity_count(app_session, repository_id) == RECORDED_ACTIVITY


def test_an_unconnected_repository_is_explained(app_session: Session, github: FakeGitHub) -> None:
    result = run("backfill", "octo-org/website")

    assert result.exit_code == 1
    assert f"octo-org/website (GitHub ID {GITHUB_ID}) isn't connected" in result.output
    assert "connect-repo octo-org/website --display-name NAME --backfill" in result.output
    assert len(github.requests) == 1  # stopped after looking the repository up


def test_a_github_error_changes_nothing(app_session: Session, repository_id: int, github: FakeGitHub) -> None:
    github.not_found("/repos/octo-org/website/pulls")

    result = run("backfill", "octo-org/website")

    assert result.exit_code == 1
    assert "GitHub found nothing at /repos/octo-org/website/pulls" in result.output
    assert "Traceback" not in result.output
    assert activity_count(app_session, repository_id) == 0
    assert repository_row(app_session, repository_id).checks_state is None


def test_a_malformed_name_never_reaches_github(github: FakeGitHub) -> None:
    result = run("backfill", "octo-org/website/../../user")

    assert result.exit_code == 1
    assert "is not in the form OWNER/NAME" in result.output
    assert github.requests == []


def test_without_a_token_the_output_counts_the_requests(repository_id: int, github: FakeGitHub) -> None:
    result = run("backfill", "octo-org/website")

    assert f"Used {RECORDED_REQUESTS} GitHub API requests without a token; GitHub allows 60 an hour." in result.output
    assert not any(request.has_header("Authorization") for request in github.requests)


def test_the_token_is_sent_and_never_printed(
    repository_id: int, github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", TOKEN)

    result = run("backfill", "octo-org/website")

    assert result.exit_code == 0, result.output
    assert f"Used {RECORDED_REQUESTS} GitHub API requests." in result.output
    assert all(request.get_header("Authorization") == f"Bearer {TOKEN}" for request in github.requests)
    assert TOKEN not in result.output


@pytest.mark.parametrize("code", [401, 403, 404, 500])
def test_the_token_is_never_printed_on_an_error(
    repository_id: int, github: FakeGitHub, monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", TOKEN)
    path = "/repos/octo-org/website/issues"
    github.errors[path] = urllib.error.HTTPError(API_BASE + path, code, "error", Message(), None)

    result = run("backfill", "octo-org/website")

    assert result.exit_code == 1
    assert TOKEN not in result.output
    assert "Traceback" not in result.output


# ---------------------------------------------------- connect-repo --backfill


def test_connect_repo_can_backfill_at_once(app_session: Session, project_slug: str, github: FakeGitHub) -> None:
    result = run("connect-repo", "octo-org/website", "--display-name", "Website", "--project", project_slug, "--backfill")

    assert result.exit_code == 0, result.output
    assert f'Connected octo-org/website (GitHub ID {GITHUB_ID}) to "{project_slug}"' in result.output
    assert f"Backfilled octo-org/website: {RECORDED_ACTIVITY} new items" in result.output
    page = load_status_page(app_session, project_slug)
    assert page is not None
    assert len(page["activity"]) == RECORDED_ACTIVITY
    assert len(page["notes"]) == 2


def test_connect_repo_with_a_github_error_connects_nothing(
    app_session: Session, project_slug: str, github: FakeGitHub
) -> None:
    github.not_found("/repos/octo-org/website/actions/runs")

    result = run("connect-repo", "octo-org/website", "--display-name", "Website", "--project", project_slug, "--backfill")

    assert result.exit_code == 1
    assert "GitHub found nothing at /repos/octo-org/website/actions/runs" in result.output
    assert app_session.scalar(select(models.Repository).where(models.Repository.github_id == GITHUB_ID)) is None


# ------------------------------------------------------------- store_history


def test_store_history_refuses_another_repositorys_plan(app_session: Session, repository_id: int, load_payload) -> None:
    opened = translate_event("issues", load_payload("issues_opened"), datetime.now(UTC))
    other = models.Repository(github_id=GITHUB_ID + 1, full_name="octo-org/other", display_name="Other")

    with pytest.raises(ValueError, match="another repository"):
        store_history(app_session, other, BackfillPlan(activity=[opened], notes=[], checks_state=None, skipped=0))
