"""Tests for the schema against a real SQL Server: constraints, defaults and round trips.

Every test runs in a transaction that is rolled back afterwards (the `session`
fixture in conftest.py), so the database is left as it was.
"""

from datetime import UTC, datetime, timedelta, timezone
from uuid import uuid4

import pytest
from sqlalchemy import delete, func, insert, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import models

pytestmark = pytest.mark.database

# A GitHub repository ID that real repositories won't have for a long time.
TEST_GITHUB_ID = 9_000_000_000_001


def make_project(**overrides: object) -> models.Project:
    values: dict[str, object] = {"slug": f"test-{uuid4().hex[:12]}", "name": "Test project", "status": "on_track"}
    return models.Project(**(values | overrides))


def make_repository(project: models.Project, github_id: int = TEST_GITHUB_ID) -> models.Repository:
    return models.Repository(project=project, github_id=github_id, full_name="octo-org/website", display_name="Website")


def make_event(repository: models.Repository, **overrides: object) -> models.ActivityEvent:
    values: dict[str, object] = {
        "repository": repository,
        "kind": "feature_finished",
        "title": "Finished and added: Online ordering form",
        "occurred_at": datetime(2026, 12, 5, 14, 30, tzinfo=UTC),
        "source_key": "pull_request:42:merged",
    }
    return models.ActivityEvent(**(values | overrides))


def test_text_from_github_keeps_non_ascii_characters(session: Session) -> None:
    title = "Finished and added: Crème brûlée on the menu ☕🎂 (日本語)"
    event = make_event(make_repository(make_project(name="Café Ünïcode")), title=title)
    session.add(event)
    session.flush()
    session.expire_all()  # read back from the database, not the identity map

    assert event.title == title
    assert event.repository.project.name == "Café Ünïcode"


def test_timestamps_are_stored_and_read_back_as_utc(session: Session) -> None:
    # A commit time as GitHub sends it, with the author's -05:00 offset.
    local_time = datetime(2026, 12, 5, 9, 30, tzinfo=timezone(timedelta(hours=-5)))
    event = make_event(make_repository(make_project()), occurred_at=local_time)
    session.add(event)
    session.flush()

    # The value exactly as SQL Server holds it, offset included.
    stored = session.execute(
        text("SELECT CAST(occurred_at AS NVARCHAR(40)) FROM activity_events WHERE id = :id"),
        {"id": event.id},
    ).scalar_one()
    session.expire_all()

    assert stored == "2026-12-05 14:30:00.0000000 +00:00"
    assert event.occurred_at == local_time
    assert event.occurred_at.tzinfo is UTC


def test_created_at_defaults_to_the_current_utc_time(session: Session) -> None:
    project = make_project()
    session.add(project)
    session.flush()
    session.refresh(project)

    assert project.created_at.tzinfo is UTC
    assert abs(project.created_at - datetime.now(UTC)) < timedelta(minutes=2)


def test_a_delivery_id_can_only_be_stored_once(session: Session) -> None:
    record_delivery = insert(models.WebhookDelivery).values(delivery_id=uuid4(), event="push")
    session.execute(record_delivery)

    with pytest.raises(IntegrityError), session.begin_nested():
        session.execute(record_delivery)


def test_delivery_ids_round_trip_as_uuids(session: Session) -> None:
    delivery_id = uuid4()
    session.add(models.WebhookDelivery(delivery_id=delivery_id, event="pull_request"))
    session.flush()
    session.expire_all()

    delivery = session.get(models.WebhookDelivery, delivery_id)

    assert delivery is not None
    assert delivery.delivery_id == delivery_id
    assert delivery.received_at.tzinfo is UTC


def test_the_same_activity_is_stored_only_once_per_repository(session: Session) -> None:
    project = make_project()
    website = make_repository(project)
    mobile_app = make_repository(project, github_id=TEST_GITHUB_ID + 1)
    session.add_all([make_event(website), make_event(mobile_app)])  # same source_key, different repositories
    session.flush()

    with pytest.raises(IntegrityError), session.begin_nested():
        session.add(make_event(website))


def test_a_github_repository_belongs_to_only_one_project(session: Session) -> None:
    session.add(make_repository(make_project()))
    session.flush()

    with pytest.raises(IntegrityError), session.begin_nested():
        session.add(make_repository(make_project()))


def test_a_github_comment_is_only_one_note_but_notes_without_one_can_repeat(session: Session) -> None:
    # The unique index is filtered: a plain UNIQUE constraint would allow only
    # one note without a comment, and every seeded note has none.
    project = make_project()
    project.progress_notes.extend(
        [
            models.ProgressNote(body="Design is signed off.", author="Portfull"),
            models.ProgressNote(body="Menu pages are live.", author="Portfull"),
            models.ProgressNote(body="Ordering is next.", author="octocat", github_comment_id=TEST_GITHUB_ID),
        ]
    )
    session.add(project)
    session.flush()

    with pytest.raises(IntegrityError, match="ix_progress_notes_github_comment_id"), session.begin_nested():
        session.add(
            models.ProgressNote(project=project, body="The same comment.", author="octocat", github_comment_id=TEST_GITHUB_ID)
        )


@pytest.mark.parametrize(
    ("table", "column", "value"),
    [
        ("projects", "status", "finished"),
        ("milestones", "state", "blocked"),
        ("activity_events", "kind", "comment_added"),
        ("repositories", "checks_state", "skipped"),
    ],
)
def test_the_database_rejects_unknown_codes(session: Session, table: str, column: str, value: str) -> None:
    # Raw SQL skips the Python-side check, so this tests the CHECK constraint itself.
    project = make_project()
    event = make_event(make_repository(project))
    milestone = models.Milestone(project=project, position=1, title="Design", state="done")
    session.add_all([event, milestone])
    session.flush()
    row_ids = {
        "projects": project.id,
        "milestones": milestone.id,
        "activity_events": event.id,
        "repositories": event.repository.id,
    }

    # table and column come from the parametrize list above, never from input.
    with pytest.raises(IntegrityError, match=f"ck_{table}_{column}"), session.begin_nested():
        session.execute(
            text(f"UPDATE {table} SET {column} = :value WHERE id = :id"),
            {"value": value, "id": row_ids[table]},
        )


def test_deleting_a_project_deletes_everything_it_owns(session: Session) -> None:
    project = make_project()
    repository = make_repository(project)
    project.milestones.append(models.Milestone(position=1, title="Design", state="done"))
    project.progress_notes.append(models.ProgressNote(body="Design is signed off.", author="Jordan"))
    project.next_steps.append(models.NextStep(position=1, title="Build the menu pages"))
    session.add_all([project, make_event(repository)])
    session.flush()
    project_id, repository_id = project.id, repository.id

    # A Core DELETE, so the database's ON DELETE CASCADE does the work, not the ORM.
    session.execute(delete(models.Project).where(models.Project.id == project_id))

    remaining = {
        model.__tablename__: session.scalar(select(func.count()).select_from(model).where(condition))
        for model, condition in [
            (models.Repository, models.Repository.project_id == project_id),
            (models.ActivityEvent, models.ActivityEvent.repository_id == repository_id),
            (models.Milestone, models.Milestone.project_id == project_id),
            (models.ProgressNote, models.ProgressNote.project_id == project_id),
            (models.NextStep, models.NextStep.project_id == project_id),
        ]
    }
    assert remaining == dict.fromkeys(remaining, 0)
