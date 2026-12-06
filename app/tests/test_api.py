"""Tests for GET /api/projects/<slug> (api.py)."""

import logging
from collections.abc import Callable, Iterator
from contextlib import nullcontext
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest
from flask.testing import FlaskClient
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

import api
import database
import models
from app import app
from seed import DEMO_MILESTONES, DEMO_PROJECT_SLUG, seed_demo_project

# The webhook tests' helpers, for the end-to-end test: sign and post like GitHub.
from test_webhooks import SECRET, encode, post_delivery

LoadPayload = Callable[[str], dict[str, Any]]

REPOSITORY_ID = 9_000_000_000_101  # the placeholder repository in every test payload


@pytest.fixture
def client() -> FlaskClient:
    app.config.update(TESTING=True)
    return app.test_client()


@pytest.fixture
def fresh_engine_cache() -> Iterator[None]:
    # get_engine() is cached; a test that changes DATABASE_URL must clear it.
    database.get_engine.cache_clear()
    yield
    database.get_engine.cache_clear()


# ------------------------------------------------------ without a database


@pytest.mark.usefixtures("fresh_engine_cache")
def test_without_a_database_says_so_with_a_code(client: FlaskClient, monkeypatch: pytest.MonkeyPatch) -> None:
    # The page shows its sample data only for this code; a 503 from a host's
    # proxy (answered while the app is down or starting) has no such code.
    monkeypatch.setenv("DATABASE_URL", " ")

    response = client.get(f"/api/projects/{DEMO_PROJECT_SLUG}")

    assert response.status_code == 503
    assert response.json == {"error": "the database is not configured", "code": "database_not_configured"}


def test_a_slug_longer_than_any_project_has_is_404_without_the_database(
    client: FlaskClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail() -> None:
        raise AssertionError("the API touched the database")

    monkeypatch.setattr(database, "get_engine", fail)

    response = client.get("/api/projects/" + "a" * 101)

    assert response.status_code == 404
    assert response.json == {"error": "project not found"}


def test_a_database_error_is_500_and_logged(
    client: FlaskClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(session: object, slug: str) -> None:
        raise OperationalError("SELECT ...", {}, Exception("connection refused"))

    monkeypatch.setattr(database, "get_session", lambda: nullcontext(None))
    monkeypatch.setattr(api, "load_status_page", broken)

    response = client.get(f"/api/projects/{DEMO_PROJECT_SLUG}")

    assert response.status_code == 500
    assert response.json == {"error": "database error"}
    assert f"Couldn't load project '{DEMO_PROJECT_SLUG}': database error." in caplog.text


@pytest.mark.usefixtures("fresh_engine_cache")
def test_responses_are_never_cached(client: FlaskClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", " ")

    assert client.get(f"/api/projects/{DEMO_PROJECT_SLUG}").headers["Cache-Control"] == "no-store"


# ---------------------------------------------------------- with the database


@pytest.mark.database
def test_returns_the_demo_projects_written_progress(client: FlaskClient, app_session: Session) -> None:
    seed_demo_project(app_session)  # no-op if the developer's database already has it
    app_session.flush()

    response = client.get(f"/api/projects/{DEMO_PROJECT_SLUG}")

    assert response.status_code == 200
    assert response.mimetype == "application/json"
    assert response.headers["Cache-Control"] == "no-store"
    page = response.json
    assert page["slug"] == DEMO_PROJECT_SLUG
    assert page["name"] == "Acme Bakery"
    assert [(item["title"], item["state"]) for item in page["milestones"]] == DEMO_MILESTONES
    # A database seeded earlier keeps its older notes, so check the shape only.
    assert page["notes"]
    assert all(set(note) == {"id", "body", "author", "createdAt"} for note in page["notes"])
    assert "nextSteps" not in page
    assert page["updatedAt"].endswith("Z")


@pytest.mark.database
def test_unknown_project_is_404(client: FlaskClient, app_session: Session) -> None:
    response = client.get("/api/projects/no-such-project")

    assert response.status_code == 404
    assert response.json == {"error": "project not found"}


@pytest.mark.database
def test_a_stored_webhook_is_the_newest_activity(
    client: FlaskClient, app_session: Session, load_payload: LoadPayload, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The whole pipeline in one test: a signed delivery in, the page's data out.
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", SECRET)
    project = models.Project(slug=f"test-{uuid4().hex[:12]}", name="Test project", status="on_track")
    app_session.add(
        models.Repository(project=project, github_id=REPOSITORY_ID, full_name="octo-org/website", display_name="Website")
    )
    app_session.flush()
    slug = project.slug

    delivered = post_delivery(client, encode(load_payload("pull_request_closed_merged")), event="pull_request")
    response = client.get(f"/api/projects/{slug}")

    assert delivered.json == {"status": "stored", "activity": 1}
    assert response.status_code == 200
    [item] = response.json["activity"]
    assert item["kind"] == "feature_finished"
    assert item["title"] == "Finished and added: Online ordering form"
    assert item["repository"] == "Website"
    assert item["occurredAt"] == "2026-12-05T14:30:00Z"
    assert response.json["repositories"] == [{"displayName": "Website", "checks": None}]


@pytest.mark.database
def test_a_playground_lists_only_recent_issues_and_links_to_its_repository(
    client: FlaskClient, app_session: Session, load_payload: LoadPayload, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", SECRET)
    project = models.Project(slug=f"test-{uuid4().hex[:12]}", name="Playground", status="on_track", is_playground=True)
    app_session.add(
        models.Repository(project=project, github_id=REPOSITORY_ID, full_name="octo-org/website", display_name="Website")
    )
    app_session.flush()
    slug = project.slug
    old_issue = load_payload("issues_opened")  # opened 2026-12-04, more than 24 hours ago
    new_issue = load_payload("issues_opened")
    new_issue["issue"].update(
        number=18,
        title="Hello from a visitor",
        created_at=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    )

    for payload in (old_issue, new_issue):
        assert post_delivery(client, encode(payload), event="issues").json == {"status": "stored", "activity": 1}
    response = client.get(f"/api/projects/{slug}")

    assert [item["title"] for item in response.json["activity"]] == ["Added to the list: Hello from a visitor"]
    assert response.json["playground"]["repositoryUrl"] == "https://github.com/octo-org/website"
    assert response.json["playground"]["newIssueUrl"].startswith("https://github.com/octo-org/website/issues/new?")


@pytest.mark.database
def test_errors_are_not_logged_for_a_missing_project(
    client: FlaskClient, app_session: Session, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING)

    client.get("/api/projects/no-such-project")

    assert caplog.text == ""
