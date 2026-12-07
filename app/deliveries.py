"""Storing a verified webhook delivery: deduplicate it, then store what it means.

record_delivery() works inside the caller's transaction and never commits, so
a delivery and what it brings (activity, checks, the developer's notes) are
stored together or not at all. If processing fails, nothing is stored, and a
manual redelivery from GitHub still works. apply_translation() is the storing
half, which the backfill uses too.
"""

from dataclasses import dataclass, field
from typing import Literal
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from github_events import DeveloperNote, Translation
from models import ActivityEvent, ProgressNote, Repository, WebhookDelivery

# The constraints whose violations are expected; see models.NAMING_CONVENTION.
DELIVERY_PRIMARY_KEY = "pk_webhook_deliveries"
ACTIVITY_SOURCE_KEY = "uq_activity_events_repository_id_source_key"
NOTE_COMMENT_ID = "ix_progress_notes_github_comment_id"


@dataclass(frozen=True)
class DeliveryResult:
    """What happened to a delivery.

    stored lists the new activity, if any. repository_id is set when the
    delivery was stored for a connected repository, so the live feed knows
    whose pages to update, even when it brought only a change of checks.
    notes_changed says the project's notes were written or removed, so open
    pages need them again.
    """

    status: Literal["stored", "duplicate", "ignored"]
    reason: str | None = None
    stored: list[ActivityEvent] = field(default_factory=list)
    repository_id: int | None = None
    notes_changed: bool = False


def record_delivery(session: Session, delivery_id: UUID, event: str, translation: Translation) -> DeliveryResult:
    """Record the delivery ID, then store the translation for its repository.

    A delivery ID seen before is a redelivery: nothing else happens. Every
    other verified delivery is recorded, even one that's ignored, so the
    rule for duplicates is the same for all of them. The caller commits.
    """
    try:
        with session.begin_nested():
            session.add(WebhookDelivery(delivery_id=delivery_id, event=event))
    except IntegrityError as error:
        if not _violates(error, DELIVERY_PRIMARY_KEY):
            raise
        return DeliveryResult("duplicate")

    if translation.ignored:
        return DeliveryResult("ignored", translation.ignored_reason)

    repository = session.scalar(select(Repository).where(Repository.github_id == translation.repository_github_id))
    if repository is None:
        return DeliveryResult("ignored", "repository not connected")

    applied = apply_translation(session, repository, translation)
    session.flush()
    return DeliveryResult(
        "stored", stored=applied.stored, repository_id=repository.id, notes_changed=applied.notes_changed
    )


@dataclass(frozen=True)
class AppliedTranslation:
    """What apply_translation() changed: the new activity, if any, and whether the notes changed."""

    stored: list[ActivityEvent] = field(default_factory=list)
    notes_changed: bool = False


def apply_translation(session: Session, repository: Repository, translation: Translation) -> AppliedTranslation:
    """Store what a translation means for a connected repository. The caller commits.

    Shared by webhook deliveries and the backfill, which has no delivery ID.
    An activity that's already stored (same repository and source_key) is
    skipped, so the two never store the same event twice.
    """
    if translation.checks_state is not None:
        repository.checks_state = translation.checks_state

    stored: list[ActivityEvent] = []
    new = translation.activity
    if new is not None:
        # repository_id rather than repository=: assigning the relationship
        # would append to repository.activity_events, and the flush that
        # begin_nested() starts with would then insert the row outside the
        # savepoint, where a duplicate couldn't be recovered from.
        activity = ActivityEvent(
            repository_id=repository.id,
            kind=new.kind,
            title=new.title,
            occurred_at=new.occurred_at,
            source_key=new.source_key,
        )
        try:
            with session.begin_nested():
                session.add(activity)
        except IntegrityError as error:
            # The backfill or an earlier delivery (perhaps a replayed body with
            # a new delivery ID) already stored this activity.
            if not _violates(error, ACTIVITY_SOURCE_KEY):
                raise
        else:
            stored.append(activity)

    notes_changed = False
    if translation.note is not None:
        _write_note(session, repository.project_id, translation.note)
        notes_changed = True
    if translation.removed_note_comment_id is not None:
        notes_changed = _remove_note(session, translation.removed_note_comment_id)

    return AppliedTranslation(stored, notes_changed)


def _write_note(session: Session, project_id: int, note: DeveloperNote) -> None:
    """Store the comment's note, or rewrite it if the comment has one already.

    Matched by comment ID alone, which is unique across GitHub. Rewriting
    covers an edit, a "created" replayed under a new delivery ID, and an
    "edited" that arrives before its "created". The note follows the
    repository's project.
    """
    existing = _note_for_comment(session, note.comment_id)
    if existing is None:
        try:
            with session.begin_nested():
                session.add(
                    ProgressNote(
                        project_id=project_id,
                        github_comment_id=note.comment_id,
                        body=note.body,
                        author=note.author,
                        created_at=note.created_at,
                    )
                )
            return
        except IntegrityError as error:
            if not _violates(error, NOTE_COMMENT_ID):
                raise
            # A delivery for the same comment stored it meanwhile; SQL Server
            # made this insert wait for that one's commit, so it's readable now.
            existing = _note_for_comment(session, note.comment_id)
            if existing is None:
                raise
    existing.project_id = project_id
    existing.body = note.body
    existing.author = note.author


def _remove_note(session: Session, comment_id: int) -> bool:
    """Delete the comment's note; True if there was one."""
    result = session.execute(delete(ProgressNote).where(ProgressNote.github_comment_id == comment_id))
    return result.rowcount > 0


def _note_for_comment(session: Session, comment_id: int) -> ProgressNote | None:
    return session.scalar(select(ProgressNote).where(ProgressNote.github_comment_id == comment_id))


def _violates(error: IntegrityError, constraint_name: str) -> bool:
    """True if SQL Server's message names the constraint (it quotes the name)."""
    return f"'{constraint_name}'" in str(error.orig)
