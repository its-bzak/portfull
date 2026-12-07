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
import deliveries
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


def test_apply_translation_stores_without_recording_a_delivery(
    session: Session, repository: models.Repository, translate: Callable[..., Translation]
) -> None:
    # The backfill's way in: it has no delivery ID to record.
    deliveries_before = count(session, models.WebhookDelivery)

    applied = deliveries.apply_translation(session, repository, translate("workflow_run", "workflow_run_completed"))
    session.flush()

    assert [event.source_key for event in applied.stored] == [event.source_key for event in events_of(session, repository)]
    assert len(applied.stored) == 1
    assert repository.checks_state == "passing"
    assert applied.notes_changed is False
    assert count(session, models.WebhookDelivery) == deliveries_before


def test_a_delivery_of_activity_already_applied_stores_no_second_copy(
    session: Session, repository: models.Repository, translate: Callable[..., Translation]
) -> None:
    # A backfilled event, then the webhook for the same event.
    deliveries.apply_translation(session, repository, translate("issues", "issues_opened"))

    result = record_delivery(session, uuid4(), "issues", translate("issues", "issues_opened"))

    assert (result.status, result.stored) == ("stored", [])
    assert len(events_of(session, repository)) == 1


# ------------------------------------------------------- the developer's notes

COMMENT_ID = 9_000_000_000_501  # the comment in the issue_comment payloads


def notes_of(session: Session, repository: models.Repository) -> list[models.ProgressNote]:
    session.expire_all()  # read back from the database, not the identity map
    statement = (
        select(models.ProgressNote)
        .where(models.ProgressNote.project_id == repository.project_id)
        .order_by(models.ProgressNote.id)
    )
    return list(session.scalars(statement))


def test_an_update_comment_stores_a_note_for_the_project(
    session: Session, repository: models.Repository, translate: Callable[..., Translation]
) -> None:
    result = record_delivery(session, uuid4(), "issue_comment", translate("issue_comment", "issue_comment_created"))

    assert (result.status, result.stored, result.repository_id) == ("stored", [], repository.id)
    assert result.notes_changed is True
    [note] = notes_of(session, repository)
    assert note.github_comment_id == COMMENT_ID
    assert note.author == "octocat"
    assert note.body.startswith("The online ordering form is ready for review.\n")
    assert note.created_at == datetime(2026, 12, 5, 14, 30, tzinfo=UTC)  # the comment's, not the delivery's
    assert events_of(session, repository) == []  # a message isn't activity


def test_an_edit_rewrites_the_note_in_place(
    session: Session, repository: models.Repository, translate: Callable[..., Translation]
) -> None:
    record_delivery(session, uuid4(), "issue_comment", translate("issue_comment", "issue_comment_created"))
    [original] = notes_of(session, repository)
    original_id = original.id

    result = record_delivery(session, uuid4(), "issue_comment", translate("issue_comment", "issue_comment_edited"))

    assert result.notes_changed is True
    [edited] = notes_of(session, repository)
    assert edited.id == original_id
    assert edited.body.endswith("so customers can pay online.")
    assert edited.created_at == datetime(2026, 12, 5, 14, 30, tzinfo=UTC)


def test_an_edit_that_arrives_first_stores_the_note(
    session: Session, repository: models.Repository, translate: Callable[..., Translation]
) -> None:
    # Or a comment edited into an /update: either way there's no note yet.
    record_delivery(session, uuid4(), "issue_comment", translate("issue_comment", "issue_comment_edited"))

    [note] = notes_of(session, repository)
    assert note.github_comment_id == COMMENT_ID


def test_a_replayed_comment_under_a_new_delivery_id_stays_one_note(
    session: Session, repository: models.Repository, translate: Callable[..., Translation]
) -> None:
    # The delivery ID isn't signed; the comment ID is the second line of defence.
    translation = translate("issue_comment", "issue_comment_created")

    record_delivery(session, uuid4(), "issue_comment", translation)
    replay = record_delivery(session, uuid4(), "issue_comment", translation)

    assert replay.status == "stored"
    assert len(notes_of(session, repository)) == 1


def test_a_redelivered_comment_is_a_duplicate_and_changes_nothing(
    session: Session, repository: models.Repository, translate: Callable[..., Translation]
) -> None:
    delivery_id = uuid4()
    translation = translate("issue_comment", "issue_comment_created")

    record_delivery(session, delivery_id, "issue_comment", translation)
    second = record_delivery(session, delivery_id, "issue_comment", translation)

    assert second.status == "duplicate"
    assert second.notes_changed is False
    assert len(notes_of(session, repository)) == 1


@pytest.mark.parametrize(
    ("payload_name", "changes"),
    [
        ("issue_comment_deleted", {}),
        ("issue_comment_edited", {"body": "Thanks, looks good!"}),
    ],
    ids=["deleted", "edited without /update"],
)
def test_a_comment_that_is_no_longer_an_update_removes_its_note(
    session: Session,
    repository: models.Repository,
    translate: Callable[..., Translation],
    load_payload: LoadPayload,
    payload_name: str,
    changes: dict[str, Any],
) -> None:
    record_delivery(session, uuid4(), "issue_comment", translate("issue_comment", "issue_comment_created"))
    payload = load_payload(payload_name)
    payload["comment"].update(changes)

    result = record_delivery(session, uuid4(), "issue_comment", translate_event("issue_comment", payload, RECEIVED_AT))

    assert result.status == "stored"
    assert result.notes_changed is True
    assert notes_of(session, repository) == []


def test_removing_a_note_that_was_never_stored_changes_nothing(
    session: Session, repository: models.Repository, translate: Callable[..., Translation]
) -> None:
    # Deleting any comment on any issue sends a delivery; most were never messages.
    result = record_delivery(session, uuid4(), "issue_comment", translate("issue_comment", "issue_comment_deleted"))

    assert result.status == "stored"
    assert result.notes_changed is False


def test_notes_not_from_github_are_left_alone(
    session: Session, repository: models.Repository, translate: Callable[..., Translation]
) -> None:
    seeded = models.ProgressNote(project_id=repository.project_id, body="Design is signed off.", author="Portfull")
    session.add(seeded)
    session.flush()

    record_delivery(session, uuid4(), "issue_comment", translate("issue_comment", "issue_comment_created"))
    record_delivery(session, uuid4(), "issue_comment", translate("issue_comment", "issue_comment_deleted"))

    assert [note.body for note in notes_of(session, repository)] == ["Design is signed off."]


def test_a_comment_by_someone_without_write_access_stores_no_note(
    session: Session, repository: models.Repository, load_payload: LoadPayload
) -> None:
    delivery_id = uuid4()
    payload = load_payload("issue_comment_created")
    payload["comment"]["author_association"] = "NONE"

    result = record_delivery(session, delivery_id, "issue_comment", translate_event("issue_comment", payload, RECEIVED_AT))

    assert result.status == "ignored"
    assert result.notes_changed is False
    assert notes_of(session, repository) == []
    assert delivery_exists(session, delivery_id)


def test_a_comment_from_an_unconnected_repository_stores_no_note(
    session: Session, repository: models.Repository, load_payload: LoadPayload
) -> None:
    payload = load_payload("issue_comment_created")
    payload["repository"]["id"] = REPOSITORY_ID + 1  # not connected to any project

    result = record_delivery(session, uuid4(), "issue_comment", translate_event("issue_comment", payload, RECEIVED_AT))

    assert (result.status, result.reason) == ("ignored", "repository not connected")
    assert count(session, models.ProgressNote, models.ProgressNote.github_comment_id == COMMENT_ID) == 0


def test_activity_deliveries_leave_the_notes_unchanged(
    session: Session, repository: models.Repository, translate: Callable[..., Translation]
) -> None:
    result = record_delivery(session, uuid4(), "issues", translate("issues", "issues_opened"))

    assert result.notes_changed is False


def test_a_note_stored_by_a_concurrent_delivery_is_rewritten(
    session: Session,
    repository: models.Repository,
    translate: Callable[..., Translation],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Two deliveries for one comment at once: the first lookup misses the
    # other's row, so the insert hits the unique index and must update instead.
    record_delivery(session, uuid4(), "issue_comment", translate("issue_comment", "issue_comment_created"))
    real_lookup = deliveries._note_for_comment
    lookups: list[int] = []

    def lookup_that_misses_once(lookup_session: Session, comment_id: int) -> models.ProgressNote | None:
        lookups.append(comment_id)
        return None if len(lookups) == 1 else real_lookup(lookup_session, comment_id)

    monkeypatch.setattr(deliveries, "_note_for_comment", lookup_that_misses_once)

    result = record_delivery(session, uuid4(), "issue_comment", translate("issue_comment", "issue_comment_edited"))

    assert result.status == "stored"
    assert lookups == [COMMENT_ID, COMMENT_ID]
    [note] = notes_of(session, repository)
    assert note.body.endswith("so customers can pay online.")
