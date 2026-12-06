"""Storing a verified webhook delivery: deduplicate it, then store what it means.

record_delivery() works inside the caller's transaction and never commits, so
a delivery and its activity are stored together or not at all. If processing
fails, nothing is stored, and a manual redelivery from GitHub still works.
"""

from dataclasses import dataclass, field
from typing import Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from github_events import Translation
from models import ActivityEvent, Repository, WebhookDelivery

# The constraints whose violations are expected; see models.NAMING_CONVENTION.
DELIVERY_PRIMARY_KEY = "pk_webhook_deliveries"
ACTIVITY_SOURCE_KEY = "uq_activity_events_repository_id_source_key"


@dataclass(frozen=True)
class DeliveryResult:
    """What happened to a delivery.

    stored lists the new activity, if any. repository_id is set when the
    delivery was stored for a connected repository, so the live feed knows
    whose pages to update, even when it brought only a change of checks.
    """

    status: Literal["stored", "duplicate", "ignored"]
    reason: str | None = None
    stored: list[ActivityEvent] = field(default_factory=list)
    repository_id: int | None = None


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

    session.flush()
    return DeliveryResult("stored", stored=stored, repository_id=repository.id)


def _violates(error: IntegrityError, constraint_name: str) -> bool:
    """True if SQL Server's message names the constraint (it quotes the name)."""
    return f"'{constraint_name}'" in str(error.orig)
