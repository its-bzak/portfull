"""Tests for live.py: Socket.IO subscriptions, and stored deliveries reaching open pages.

The first group needs no database. The second posts signed deliveries to the
webhook route against SQL Server, in the rolled-back session, and checks what
a page subscribed to the project receives.
"""

from collections.abc import Callable, Iterator
from typing import Any
from uuid import uuid4

import pytest
from flask.testing import FlaskClient
from flask_socketio import SocketIOTestClient
from sqlalchemy.orm import Session

import live
import models
import status_page
from app import app
from deliveries import DeliveryResult
from test_webhooks import REPOSITORY_ID, encode, post_delivery

LoadPayload = Callable[[str], dict[str, Any]]
Connect = Callable[..., SocketIOTestClient]


@pytest.fixture
def connect() -> Iterator[Connect]:
    """Open Socket.IO test connections, as a status page does; all are closed afterwards."""
    clients: list[SocketIOTestClient] = []

    def connect_with(auth: Any = None) -> SocketIOTestClient:
        client = live.socketio.test_client(app, auth=auth)
        clients.append(client)
        return client

    yield connect_with
    for client in clients:
        if client.is_connected():
            client.disconnect()


def updates(client: SocketIOTestClient) -> list[dict[str, Any]]:
    """The project updates the client received since the last call."""
    received = client.get_received()
    assert all(message["name"] == live.UPDATE_EVENT for message in received)
    return [message["args"][0] for message in received]


# ------------------------------------------------------ without a database


@pytest.mark.parametrize(
    "auth",
    [None, "acme-bakery", {}, {"project": None}, {"project": 42}, {"project": ""}, {"project": "x" * 101}],
    ids=["none", "not-a-dict", "no-project", "null", "number", "empty", "too-long"],
)
def test_a_connection_without_a_project_slug_is_refused(connect: Connect, auth: Any) -> None:
    assert not connect(auth).is_connected()


def test_a_slug_as_long_as_the_column_is_accepted(connect: Connect) -> None:
    assert connect({"project": "x" * live.SLUG_MAX_LENGTH}).is_connected()


def test_an_update_reaches_only_the_pages_of_its_project(connect: Connect) -> None:
    ours = connect({"project": "acme-bakery"})
    theirs = connect({"project": "another-project"})

    live.socketio.emit(live.UPDATE_EVENT, {"activity": []}, to=live.room_for("acme-bakery"))

    assert updates(ours) == [{"activity": []}]
    assert updates(theirs) == []


@pytest.mark.parametrize(
    "result",
    [DeliveryResult("duplicate"), DeliveryResult("ignored", "ping"), DeliveryResult("ignored", "repository not connected")],
    ids=["duplicate", "ignored", "not-connected"],
)
def test_only_stored_deliveries_are_published(
    connect: Connect, monkeypatch: pytest.MonkeyPatch, result: DeliveryResult
) -> None:
    viewer = connect({"project": "acme-bakery"})

    def must_not_load(*args: Any, **kwargs: Any) -> None:
        pytest.fail("a delivery that wasn't stored loaded an update")

    monkeypatch.setattr(status_page, "load_live_update", must_not_load)

    with app.app_context():
        live.publish_delivery(Session(), result)

    assert updates(viewer) == []


def test_a_failure_to_publish_is_logged_and_never_raised(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    # The delivery is already committed: the webhook must still get its 200.
    def fail(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("the database went away")

    monkeypatch.setattr(status_page, "load_live_update", fail)

    with app.app_context():
        live.publish_delivery(Session(), DeliveryResult("stored", repository_id=7))

    assert "Couldn't publish the live update for repository 7." in caplog.text
    assert "the database went away" in caplog.text


# ---------------------------------------------------------- with the database


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> FlaskClient:
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", "test-webhook-secret")  # the secret test_webhooks signs with
    app.config.update(TESTING=True)
    return app.test_client()


@pytest.fixture
def project_slug(app_session: Session) -> str:
    """A new project with the payloads' repository connected; returns its slug."""
    project = models.Project(slug=f"test-{uuid4().hex[:12]}", name="Test project", status="on_track")
    app_session.add(
        models.Repository(project=project, github_id=REPOSITORY_ID, full_name="octo-org/website", display_name="Website")
    )
    app_session.flush()
    return project.slug


@pytest.mark.database
def test_a_stored_delivery_reaches_the_projects_open_pages(
    client: FlaskClient, connect: Connect, project_slug: str, load_payload: LoadPayload
) -> None:
    viewer = connect({"project": project_slug})
    elsewhere = connect({"project": "another-project"})

    response = post_delivery(client, encode(load_payload("push")), event="push")

    assert response.json == {"status": "stored", "activity": 1}
    [update] = updates(viewer)
    assert update["repositories"] == [{"displayName": "Website", "checks": None}]
    # The same item the API serves, so a live page and a reloaded one agree.
    page = client.get(f"/api/projects/{project_slug}").json
    assert update["activity"] == page["activity"]
    assert update["activity"][0]["title"] == "3 changes saved"
    assert updates(elsewhere) == []


@pytest.mark.database
def test_checks_starting_send_an_update_without_activity(
    client: FlaskClient, connect: Connect, project_slug: str, load_payload: LoadPayload
) -> None:
    viewer = connect({"project": project_slug})
    started = load_payload("workflow_run_completed") | {"action": "in_progress"}
    started["workflow_run"].update(status="in_progress", conclusion=None)

    post_delivery(client, encode(started), event="workflow_run")

    assert updates(viewer) == [{"activity": [], "repositories": [{"displayName": "Website", "checks": "pending"}]}]


@pytest.mark.database
def test_a_redelivery_sends_nothing_more(
    client: FlaskClient, connect: Connect, project_slug: str, load_payload: LoadPayload
) -> None:
    viewer = connect({"project": project_slug})
    body = encode(load_payload("issues_opened"))
    delivery_id = str(uuid4())

    post_delivery(client, body, event="issues", headers={"X-GitHub-Delivery": delivery_id})
    assert len(updates(viewer)) == 1

    response = post_delivery(client, body, event="issues", headers={"X-GitHub-Delivery": delivery_id})

    assert response.json == {"status": "duplicate"}
    assert updates(viewer) == []


@pytest.mark.database
@pytest.mark.parametrize(
    ("event", "payload_name", "other_repository"),
    [("ping", "ping", False), ("push", "push", True)],
    ids=["ping", "unconnected-repository"],
)
def test_ignored_deliveries_send_nothing(
    client: FlaskClient,
    connect: Connect,
    project_slug: str,
    load_payload: LoadPayload,
    event: str,
    payload_name: str,
    other_repository: bool,
) -> None:
    viewer = connect({"project": project_slug})
    payload = load_payload(payload_name)
    if other_repository:
        payload["repository"]["id"] = REPOSITORY_ID + 1  # not connected to any project

    response = post_delivery(client, encode(payload), event=event)

    assert response.json["status"] == "ignored"
    assert updates(viewer) == []


@pytest.mark.database
def test_the_developers_messages_reach_open_pages_as_they_change(
    client: FlaskClient, connect: Connect, project_slug: str, load_payload: LoadPayload
) -> None:
    viewer = connect({"project": project_slug})

    post_delivery(client, encode(load_payload("issue_comment_created")), event="issue_comment")

    [update] = updates(viewer)
    assert update["activity"] == []
    [note] = update["notes"]
    assert note["author"] == "octocat"
    assert note["body"].endswith("so customers can pay when they order.")
    # The same notes the API serves, so a live page and a reloaded one agree.
    assert update["notes"] == client.get(f"/api/projects/{project_slug}").json["notes"]

    post_delivery(client, encode(load_payload("issue_comment_edited")), event="issue_comment")

    [update] = updates(viewer)
    [note] = update["notes"]
    assert note["body"].endswith("so customers can pay online.")

    post_delivery(client, encode(load_payload("issue_comment_deleted")), event="issue_comment")

    assert updates(viewer) == [{"activity": [], "repositories": [{"displayName": "Website", "checks": None}], "notes": []}]


@pytest.mark.database
def test_a_comment_that_changes_no_note_sends_no_notes(
    client: FlaskClient, connect: Connect, project_slug: str, load_payload: LoadPayload
) -> None:
    # Deleting a comment that was never a message: the page keeps what it shows.
    viewer = connect({"project": project_slug})

    post_delivery(client, encode(load_payload("issue_comment_deleted")), event="issue_comment")

    assert updates(viewer) == [{"activity": [], "repositories": [{"displayName": "Website", "checks": None}]}]


@pytest.mark.database
def test_a_comment_by_someone_without_write_access_sends_nothing(
    client: FlaskClient, connect: Connect, project_slug: str, load_payload: LoadPayload
) -> None:
    viewer = connect({"project": project_slug})
    payload = load_payload("issue_comment_created")
    payload["comment"]["author_association"] = "NONE"

    response = post_delivery(client, encode(payload), event="issue_comment")

    assert response.json["status"] == "ignored"
    assert updates(viewer) == []
