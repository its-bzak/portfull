"""Tests for POST /webhooks/github (webhooks.py).

Requests are signed with a test secret set through monkeypatch, never the
value in .env. The first group proves that rejected deliveries never reach the
database; the second runs against SQL Server, in the rolled-back session.
"""

import hashlib
import hmac
import json
import logging
from collections.abc import Callable
from typing import Any
from uuid import UUID, uuid4

import pytest
from flask.testing import FlaskClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from werkzeug.test import TestResponse

import database
import models
from app import app

LoadPayload = Callable[[str], dict[str, Any]]

URL = "/webhooks/github"
SECRET = "test-webhook-secret"
REPOSITORY_ID = 9_000_000_000_101  # the placeholder repository in every test payload


def sign(body: bytes, secret: str = SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def encode(payload: object) -> bytes:
    return json.dumps(payload).encode("utf-8")


def post_delivery(
    client: FlaskClient,
    body: bytes,
    *,
    event: str = "push",
    content_type: str = "application/json",
    headers: dict[str, str | None] | None = None,
) -> TestResponse:
    """POST a delivery the way GitHub does; headers overrides (None removes) a header."""
    all_headers: dict[str, str | None] = {
        "X-GitHub-Event": event,
        "X-GitHub-Delivery": str(uuid4()),
        "X-Hub-Signature-256": sign(body),
        "User-Agent": "GitHub-Hookshot/0123abc",
    } | (headers or {})
    sent = {name: value for name, value in all_headers.items() if value is not None}
    return client.post(URL, data=body, headers=sent, content_type=content_type)


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> FlaskClient:
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", SECRET)
    app.config.update(TESTING=True)
    return app.test_client()


# ------------------------------------------------------ without a database


class TestRejectedBeforeTheDatabase:
    """Every rejection happens before the database is touched."""

    @pytest.fixture(autouse=True)
    def database_must_not_be_touched(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def fail() -> None:
            raise AssertionError("the webhook route touched the database")

        monkeypatch.setattr(database, "get_engine", fail)

    def test_missing_signature_is_401(self, client: FlaskClient) -> None:
        response = post_delivery(client, b"{}", headers={"X-Hub-Signature-256": None})

        assert response.status_code == 401
        assert response.json == {"error": "invalid signature"}

    def test_signature_from_another_secret_is_401(self, client: FlaskClient) -> None:
        body = b"{}"

        response = post_delivery(client, body, headers={"X-Hub-Signature-256": sign(body, "another-secret")})

        assert response.status_code == 401

    def test_signature_of_another_body_is_401(self, client: FlaskClient) -> None:
        response = post_delivery(client, b'{"action": "opened"}', headers={"X-Hub-Signature-256": sign(b"{}")})

        assert response.status_code == 401

    def test_non_ascii_signature_is_401_not_500(self, client: FlaskClient) -> None:
        response = post_delivery(client, b"{}", headers={"X-Hub-Signature-256": "sha256=é" + "0" * 63})

        assert response.status_code == 401

    def test_signature_is_checked_before_the_body_is_parsed(self, client: FlaskClient) -> None:
        # Not JSON and unsigned: the answer is 401, not 400.
        response = post_delivery(client, b"not json", headers={"X-Hub-Signature-256": None})

        assert response.status_code == 401

    def test_rejected_signatures_are_not_logged(self, client: FlaskClient, caplog: pytest.LogCaptureFixture) -> None:
        caplog.set_level(logging.INFO)
        forged = sign(b"{}", "another-secret")

        post_delivery(client, b"{}", headers={"X-Hub-Signature-256": forged})

        assert "invalid signature" in caplog.text
        assert forged.removeprefix("sha256=") not in caplog.text
        assert SECRET not in caplog.text

    @pytest.mark.parametrize("secret", [None, "", "   "], ids=["unset", "empty", "blank"])
    def test_without_a_secret_every_delivery_is_refused(
        self, client: FlaskClient, monkeypatch: pytest.MonkeyPatch, secret: str | None
    ) -> None:
        if secret is None:
            monkeypatch.delenv("GITHUB_WEBHOOK_SECRET")
        else:
            monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", secret)
        body = b"{}"

        # Even a body "signed" with the empty secret must not get through.
        response = post_delivery(client, body, headers={"X-Hub-Signature-256": sign(body, "")})

        assert response.status_code == 500
        assert "error" in (response.json or {})

    @pytest.mark.parametrize(
        "delivery_id", [None, "", "not-a-uuid", "12345"], ids=["missing", "empty", "text", "number"]
    )
    def test_bad_delivery_id_is_400(self, client: FlaskClient, delivery_id: str | None) -> None:
        response = post_delivery(client, b"{}", headers={"X-GitHub-Delivery": delivery_id})

        assert response.status_code == 400
        assert response.json == {"error": "X-GitHub-Delivery must be a UUID"}

    @pytest.mark.parametrize(
        "event", [None, "", "a" * 101, "Push", "pull request", "push;"],
        ids=["missing", "empty", "too-long", "upper-case", "space", "punctuation"],
    )
    def test_bad_event_header_is_400(self, client: FlaskClient, event: str | None) -> None:
        response = post_delivery(client, b"{}", headers={"X-GitHub-Event": event})

        assert response.status_code == 400
        assert response.json == {"error": "X-GitHub-Event is missing or not an event name"}

    def test_form_encoded_delivery_is_415(self, client: FlaskClient) -> None:
        # GitHub's other content type, which wraps the JSON in a form field.
        body = b"payload=%7B%7D"

        response = post_delivery(client, body, content_type="application/x-www-form-urlencoded")

        assert response.status_code == 415

    @pytest.mark.parametrize(
        ("body", "error"),
        [
            (b"not json", "body is not valid JSON"),
            (b"\xff\xfe{", "body is not valid JSON"),
            (b"[1, 2, 3]", "body is not a JSON object"),
            (b'"push"', "body is not a JSON object"),
        ],
        ids=["text", "invalid-utf-8", "array", "string"],
    )
    def test_body_that_is_not_a_json_object_is_400(self, client: FlaskClient, body: bytes, error: str) -> None:
        response = post_delivery(client, body)

        assert response.status_code == 400
        assert response.json == {"error": error}

    def test_signed_payload_missing_a_needed_field_is_400(
        self, client: FlaskClient, load_payload: LoadPayload
    ) -> None:
        payload = load_payload("push")
        del payload["repository"]

        response = post_delivery(client, encode(payload), event="push")

        assert response.status_code == 400
        assert response.json == {"error": "unexpected payload: missing repository.id"}

    def test_body_over_githubs_25_mb_cap_is_413(self, client: FlaskClient) -> None:
        assert app.config["MAX_CONTENT_LENGTH"] == 25 * 1024 * 1024
        body = b" " * (25 * 1024 * 1024 + 1)

        response = post_delivery(client, body, headers={"X-Hub-Signature-256": "sha256=" + "0" * 64})

        assert response.status_code == 413


def test_unconfigured_database_is_500(client: FlaskClient, monkeypatch: pytest.MonkeyPatch, load_payload: LoadPayload) -> None:
    def no_database() -> Session:
        raise database.DatabaseConfigError("DATABASE_URL is not set. See docs/setup.md.")

    monkeypatch.setattr(database, "get_session", no_database)

    response = post_delivery(client, encode(load_payload("ping")), event="ping")

    assert response.status_code == 500
    assert response.json == {"error": "the database is not configured"}


# ---------------------------------------------------------- with the database


def count(session: Session, model: type[models.Base], *conditions: Any) -> int:
    return session.scalar(select(func.count()).select_from(model).where(*conditions)) or 0


@pytest.fixture
def repository_id(app_session: Session) -> int:
    """The payloads' repository, connected to a new project; returns its row ID."""
    project = models.Project(slug=f"test-{uuid4().hex[:12]}", name="Test project", status="on_track")
    repository = models.Repository(
        project=project, github_id=REPOSITORY_ID, full_name="octo-org/website", display_name="Website"
    )
    app_session.add(repository)
    app_session.flush()
    return repository.id


def events_of(session: Session, repository_id: int) -> list[models.ActivityEvent]:
    statement = select(models.ActivityEvent).where(models.ActivityEvent.repository_id == repository_id)
    return list(session.scalars(statement))


def delivery_count(session: Session, delivery_id: str) -> int:
    return count(session, models.WebhookDelivery, models.WebhookDelivery.delivery_id == UUID(delivery_id))


def variant(payload: dict[str, Any], section: str, **changes: Any) -> dict[str, Any]:
    payload[section].update(changes)
    return payload


@pytest.mark.database
@pytest.mark.parametrize(
    ("event", "payload_name", "change", "kind", "title"),
    [
        ("push", "push", None, "work_saved", "3 changes saved"),
        ("pull_request", "pull_request_opened", None, "review_started", "Ready for review: Online ordering form"),
        (
            "pull_request",
            "pull_request_opened",
            lambda payload: payload | {"action": "ready_for_review"},
            "review_started",
            "Ready for review: Online ordering form",
        ),
        (
            "pull_request",
            "pull_request_closed_merged",
            None,
            "feature_finished",
            "Finished and added: Online ordering form",
        ),
        ("issues", "issues_opened", None, "item_added", "Added to the list: Menu prices showed without tax"),
        ("issues", "issues_closed", None, "item_resolved", "Resolved: Menu prices showed without tax"),
        ("workflow_run", "workflow_run_completed", None, "checks_passed", "Automated checks passed"),
        (
            "workflow_run",
            "workflow_run_completed",
            lambda payload: variant(payload, "workflow_run", conclusion="failure"),
            "checks_failed",
            "Automated checks spotted a problem; the team is on it",
        ),
    ],
    ids=["push", "pr-opened", "pr-ready-for-review", "pr-merged", "issue-opened", "issue-closed", "ci-passed", "ci-failed"],
)
def test_each_supported_event_stores_one_activity(
    client: FlaskClient,
    app_session: Session,
    repository_id: int,
    load_payload: LoadPayload,
    event: str,
    payload_name: str,
    change: Callable[[dict[str, Any]], dict[str, Any]] | None,
    kind: str,
    title: str,
) -> None:
    payload = load_payload(payload_name)
    if change is not None:
        payload = change(payload)
    delivery_id = str(uuid4())

    response = post_delivery(client, encode(payload), event=event, headers={"X-GitHub-Delivery": delivery_id})

    assert response.status_code == 200
    assert response.json == {"status": "stored", "activity": 1}
    [stored] = events_of(app_session, repository_id)
    assert (stored.kind, stored.title) == (kind, title)
    assert delivery_count(app_session, delivery_id) == 1


@pytest.mark.database
def test_redelivery_is_a_duplicate(
    client: FlaskClient, app_session: Session, repository_id: int, load_payload: LoadPayload
) -> None:
    body = encode(load_payload("issues_opened"))
    delivery_id = str(uuid4())

    first = post_delivery(client, body, event="issues", headers={"X-GitHub-Delivery": delivery_id})
    second = post_delivery(client, body, event="issues", headers={"X-GitHub-Delivery": delivery_id})

    assert first.json == {"status": "stored", "activity": 1}
    assert second.status_code == 200
    assert second.json == {"status": "duplicate"}
    assert len(events_of(app_session, repository_id)) == 1
    assert delivery_count(app_session, delivery_id) == 1


@pytest.mark.database
def test_replayed_body_with_a_new_delivery_id_adds_no_second_event(
    client: FlaskClient, app_session: Session, repository_id: int, load_payload: LoadPayload
) -> None:
    # The delivery ID isn't signed; source_key is the second line of defence.
    body = encode(load_payload("pull_request_closed_merged"))
    first_id, second_id = str(uuid4()), str(uuid4())

    post_delivery(client, body, event="pull_request", headers={"X-GitHub-Delivery": first_id})
    replay = post_delivery(client, body, event="pull_request", headers={"X-GitHub-Delivery": second_id})

    assert replay.status_code == 200
    assert replay.json == {"status": "stored", "activity": 0}
    assert len(events_of(app_session, repository_id)) == 1
    assert delivery_count(app_session, first_id) == delivery_count(app_session, second_id) == 1


@pytest.mark.database
def test_unconnected_repository_is_ignored_and_recorded(
    client: FlaskClient, app_session: Session, repository_id: int, load_payload: LoadPayload
) -> None:
    payload = variant(load_payload("push"), "repository", id=REPOSITORY_ID + 1)
    delivery_id = str(uuid4())

    response = post_delivery(client, encode(payload), event="push", headers={"X-GitHub-Delivery": delivery_id})

    assert response.status_code == 200
    assert response.json == {"status": "ignored", "reason": "repository not connected"}
    assert delivery_count(app_session, delivery_id) == 1
    assert events_of(app_session, repository_id) == []


@pytest.mark.database
def test_ping_is_ignored_and_recorded(
    client: FlaskClient, app_session: Session, repository_id: int, load_payload: LoadPayload
) -> None:
    delivery_id = str(uuid4())

    response = post_delivery(
        client, encode(load_payload("ping")), event="ping", headers={"X-GitHub-Delivery": delivery_id}
    )

    assert response.status_code == 200
    assert response.json == {"status": "ignored", "reason": "ping"}
    assert delivery_count(app_session, delivery_id) == 1


@pytest.mark.database
def test_workflow_runs_update_checks_state(
    client: FlaskClient, app_session: Session, repository_id: int, load_payload: LoadPayload
) -> None:
    def checks_state() -> str | None:
        app_session.expire_all()
        return app_session.scalar(select(models.Repository.checks_state).where(models.Repository.id == repository_id))

    started = load_payload("workflow_run_completed") | {"action": "in_progress"}
    started["workflow_run"].update(status="in_progress", conclusion=None)

    response = post_delivery(client, encode(started), event="workflow_run")
    assert response.json == {"status": "stored", "activity": 0}
    assert checks_state() == "pending"

    post_delivery(client, encode(load_payload("workflow_run_completed")), event="workflow_run")
    assert checks_state() == "passing"


@pytest.mark.database
def test_stored_deliveries_are_logged_without_secrets_or_payloads(
    client: FlaskClient,
    app_session: Session,
    repository_id: int,
    load_payload: LoadPayload,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    body = encode(load_payload("issues_opened"))
    delivery_id = str(uuid4())

    post_delivery(client, body, event="issues", headers={"X-GitHub-Delivery": delivery_id})

    assert f"Webhook delivery {delivery_id} (issues 'opened'): stored" in caplog.text
    assert SECRET not in caplog.text
    assert sign(body).removeprefix("sha256=") not in caplog.text
    assert "Menu prices" not in caplog.text  # no payload content


# ---------------------------------------------------- the developer's messages


def notes_of(session: Session, repository_id: int) -> list[models.ProgressNote]:
    session.expire_all()
    project_id = select(models.Repository.project_id).where(models.Repository.id == repository_id).scalar_subquery()
    return list(session.scalars(select(models.ProgressNote).where(models.ProgressNote.project_id == project_id)))


@pytest.mark.database
def test_an_update_comment_becomes_a_note_edits_follow_and_a_deletion_removes_it(
    client: FlaskClient, app_session: Session, repository_id: int, load_payload: LoadPayload
) -> None:
    created = post_delivery(client, encode(load_payload("issue_comment_created")), event="issue_comment")

    assert created.status_code == 200
    assert created.json == {"status": "stored", "activity": 0}
    [note] = notes_of(app_session, repository_id)
    assert note.body.endswith("so customers can pay when they order.")
    assert events_of(app_session, repository_id) == []

    edited = post_delivery(client, encode(load_payload("issue_comment_edited")), event="issue_comment")

    assert edited.json == {"status": "stored", "activity": 0}
    [note] = notes_of(app_session, repository_id)
    assert note.body.endswith("so customers can pay online.")

    deleted = post_delivery(client, encode(load_payload("issue_comment_deleted")), event="issue_comment")

    assert deleted.json == {"status": "stored", "activity": 0}
    assert notes_of(app_session, repository_id) == []


@pytest.mark.database
def test_a_redelivered_comment_is_a_duplicate(
    client: FlaskClient, app_session: Session, repository_id: int, load_payload: LoadPayload
) -> None:
    body = encode(load_payload("issue_comment_created"))
    delivery_id = str(uuid4())

    post_delivery(client, body, event="issue_comment", headers={"X-GitHub-Delivery": delivery_id})
    second = post_delivery(client, body, event="issue_comment", headers={"X-GitHub-Delivery": delivery_id})

    assert second.status_code == 200
    assert second.json == {"status": "duplicate"}
    assert len(notes_of(app_session, repository_id)) == 1
    assert delivery_count(app_session, delivery_id) == 1


@pytest.mark.database
def test_a_comment_by_someone_without_write_access_is_ignored_and_recorded(
    client: FlaskClient, app_session: Session, repository_id: int, load_payload: LoadPayload
) -> None:
    payload = variant(load_payload("issue_comment_created"), "comment", author_association="NONE")
    delivery_id = str(uuid4())

    response = post_delivery(client, encode(payload), event="issue_comment", headers={"X-GitHub-Delivery": delivery_id})

    assert response.status_code == 200
    assert response.json == {
        "status": "ignored",
        "reason": "comment by an author who can't write to the repository (NONE)",
    }
    assert notes_of(app_session, repository_id) == []
    assert delivery_count(app_session, delivery_id) == 1


@pytest.mark.database
def test_note_changes_are_logged_without_the_message(
    client: FlaskClient,
    app_session: Session,
    repository_id: int,
    load_payload: LoadPayload,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    delivery_id = str(uuid4())

    post_delivery(
        client,
        encode(load_payload("issue_comment_created")),
        event="issue_comment",
        headers={"X-GitHub-Delivery": delivery_id},
    )

    assert f"Webhook delivery {delivery_id} (issue_comment 'created'): stored, notes changed in " in caplog.text
    assert "card payments" not in caplog.text  # no message content
