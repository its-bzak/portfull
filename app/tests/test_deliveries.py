"""Tests for deliveries.py against a real SQL Server.

Every test runs in a transaction that is rolled back afterwards (the `session`
fixture in conftest.py), so the database is left as it was.
"""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

import models
from deliveries import record_delivery
from github_events import Translation, translate_event

pytestmark = pytest.mark.database

LoadPayload = Callable[[str], dict[str, Any]]

REPOSITORY_ID = 9_000_000_000_101  # the placeholder repository in every test payload
RECEIVED_AT = datetime(2026, 12, 5, 14, 31, tzinfo=UTC)


@pytest.fixture
def repository(session: Session) -> models.Repository:
    """The payloads' repository, connected to a new project."""
    project = models.Project(slug=f"test-{uuid4().hex[:12]}", name="Test project", status="on_track")
    connected = models.Repository(
        project=project, github_id=REPOSITORY_ID, full_name="octo-org/website", display_name="Website"
    )
    session.add(connected)
    session.flush()
    return connected


@pytest.fixture
def translate(load_payload: LoadPayload) -> Callable[..., Translation]:
    """Translate a test payload, optionally changing top-level fields first."""

    def translate_payload(event: str, payload_name: str, **changes: Any) -> Translation:
        return translate_event(event, load_payload(payload_name) | changes, RECEIVED_AT)

    return translate_payload


def count(session: Session, model: type[models.Base], *conditions: Any) -> int:
    return session.scalar(select(func.count()).select_from(model).where(*conditions)) or 0


def events_of(session: Session, repository: models.Repository) -> list[models.ActivityEvent]:
    return list(
        session.scalars(select(models.ActivityEvent).where(models.ActivityEvent.repository_id == repository.id))
    )


def delivery_exists(session: Session, delivery_id: UUID) -> bool:
    return count(session, models.WebhookDelivery, models.WebhookDelivery.delivery_id == delivery_id) == 1


def test_stores_the_activity_and_records_the_delivery(
    session: Session, repository: models.Repository, translate: Callable[..., Translation]
) -> None:
    delivery_id = uuid4()

    result = record_delivery(session, delivery_id, "pull_request", translate("pull_request", "pull_request_closed_merged"))
    session.expire_all()  # read back from the database, not the identity map

    assert result.status == "stored"
    assert [event.title for event in result.stored] == ["Finished and added: Online ordering form"]
    [event] = events_of(session, repository)
    assert event.kind == "feature_finished"
    assert event.title == "Finished and added: Online ordering form"
    assert event.occurred_at == datetime(2026, 12, 5, 14, 30, tzinfo=UTC)
    assert event.source_key == "pull_request:42:merged"
    delivery = session.get(models.WebhookDelivery, delivery_id)
    assert delivery is not None
    assert delivery.event == "pull_request"


def test_a_redelivery_is_a_duplicate_and_stores_nothing(
    session: Session, repository: models.Repository, translate: Callable[..., Translation]
) -> None:
    delivery_id = uuid4()
    translation = translate("issues", "issues_opened")

    first = record_delivery(session, delivery_id, "issues", translation)
    second = record_delivery(session, delivery_id, "issues", translation)

    assert first.status == "stored"
    assert second.status == "duplicate"
    assert second.stored == []
    assert len(events_of(session, repository)) == 1
    assert delivery_exists(session, delivery_id)


def test_an_unconnected_repository_is_ignored_but_the_delivery_is_recorded(
    session: Session, repository: models.Repository, load_payload: LoadPayload
) -> None:
    delivery_id = uuid4()
    payload = load_payload("push")
    payload["repository"]["id"] = REPOSITORY_ID + 1  # not connected to any project

    result = record_delivery(session, delivery_id, "push", translate_event("push", payload, RECEIVED_AT))

    assert result.status == "ignored"
    assert result.reason == "repository not connected"
    assert result.stored == []
    assert delivery_exists(session, delivery_id)
    assert events_of(session, repository) == []


def test_an_ignored_delivery_is_still_recorded(
    session: Session, repository: models.Repository, translate: Callable[..., Translation]
) -> None:
    delivery_id = uuid4()

    result = record_delivery(session, delivery_id, "ping", translate("ping", "ping"))

    assert result.status == "ignored"
    assert result.reason == "ping"
    assert delivery_exists(session, delivery_id)
    assert events_of(session, repository) == []


def test_activity_already_stored_is_skipped_and_the_delivery_kept(
    session: Session, repository: models.Repository, translate: Callable[..., Translation]
) -> None:
    # The same activity under a new delivery ID: from the backfill, or a
    # captured body replayed with a made-up ID (the ID isn't signed).
    translation = translate("issues", "issues_closed")
    first_id, second_id = uuid4(), uuid4()

    record_delivery(session, first_id, "issues", translation)
    second = record_delivery(session, second_id, "issues", translation)

    assert second.status == "stored"
    assert second.stored == []
    assert len(events_of(session, repository)) == 1
    assert delivery_exists(session, first_id)
    assert delivery_exists(session, second_id)


def test_checks_state_follows_the_workflow_run(
    session: Session,
    repository: models.Repository,
    translate: Callable[..., Translation],
    load_payload: LoadPayload,
) -> None:
    def checks_state() -> str | None:
        session.expire_all()
        return session.scalar(select(models.Repository.checks_state).where(models.Repository.id == repository.id))

    assert checks_state() is None

    started = translate("workflow_run", "workflow_run_completed", action="in_progress")
    record_delivery(session, uuid4(), "workflow_run", started)
    assert checks_state() == "pending"
    assert events_of(session, repository) == []

    record_delivery(session, uuid4(), "workflow_run", translate("workflow_run", "workflow_run_completed"))
    assert checks_state() == "passing"

    rerun_failed = load_payload("workflow_run_completed")
    rerun_failed["workflow_run"].update(conclusion="failure", run_attempt=2)
    record_delivery(session, uuid4(), "workflow_run", translate_event("workflow_run", rerun_failed, RECEIVED_AT))
    assert checks_state() == "failing"
    assert sorted(event.kind for event in events_of(session, repository)) == ["checks_failed", "checks_passed"]


def test_checks_state_changes_even_when_the_activity_is_already_stored(
    session: Session, repository: models.Repository, translate: Callable[..., Translation]
) -> None:
    # The state update is flushed before the activity's savepoint, so rolling
    # back the duplicate activity must not undo it.
    completed = translate("workflow_run", "workflow_run_completed")
    record_delivery(session, uuid4(), "workflow_run", completed)
    record_delivery(session, uuid4(), "workflow_run", translate("workflow_run", "workflow_run_completed", action="requested"))

    result = record_delivery(session, uuid4(), "workflow_run", completed)
    session.expire_all()

    assert result.status == "stored"
    assert result.stored == []
    assert session.get(models.Repository, repository.id).checks_state == "passing"
    assert len(events_of(session, repository)) == 1


def test_only_stored_results_name_their_repository(
    session: Session, repository: models.Repository, translate: Callable[..., Translation]
) -> None:
    # The live feed uses it to find the pages to update, even for a change of
    # checks with no activity.
    delivery_id = uuid4()
    started = translate("workflow_run", "workflow_run_completed", action="in_progress")

    stored = record_delivery(session, delivery_id, "workflow_run", started)
    duplicate = record_delivery(session, delivery_id, "workflow_run", started)
    ignored = record_delivery(session, uuid4(), "ping", translate("ping", "ping"))

    assert (stored.status, stored.stored, stored.repository_id) == ("stored", [], repository.id)
    assert duplicate.repository_id is None
    assert ignored.repository_id is None
