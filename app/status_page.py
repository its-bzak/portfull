"""A project's status page data, read from the database and shaped for JSON.

The shape is demoProject's in web/demo-data.js, which web/render.js renders,
so the page shows real data without changing how it draws it. Only what the
client sees leaves the server: no GitHub IDs, repository names or source
keys. There's no Flask here; api.py serves the result.

The one exception is a playground (docs/playground.md), a public demo whose
page invites visitors to open an issue: it gets its repository's URL, and
only its recent activity.

The live feed (live.py) sends updates built by load_live_update() from the
same serializers, so they can't drift from what the API returns.
"""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from models import ActivityEvent, Milestone, ProgressNote, Project, Repository

# The feed shows the newest events across the project's repositories; older
# history isn't paged in the MVP. web/index.js keeps an open page to the same
# number of items.
ACTIVITY_LIMIT = 50

# The developer's newest notes, newest first. The page shows five and the
# rest on request; older notes aren't paged in the MVP.
NOTE_LIMIT = 20

# A playground shows only this much recent activity: the page stays fresh,
# and an unwanted title doesn't stay up for long.
PLAYGROUND_WINDOW = timedelta(hours=24)
# The issue template in the playground repository (its-bzak/portfull-playground,
# .github/ISSUE_TEMPLATE/). Without it, GitHub shows a blank form instead.
PLAYGROUND_ISSUE_TEMPLATE = "say-hello.md"


def to_json_time(value: datetime) -> str:
    """Format an aware datetime as ISO 8601 UTC to the second: "2026-12-05T14:30:00Z"."""
    if value.utcoffset() is None:
        raise ValueError("Timestamps must be timezone-aware; a naive datetime has no time zone.")
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def serialize_activity(event: ActivityEvent, repository_display_name: str) -> dict[str, Any]:
    """One feed item, as the page's activity list and the live feed show it."""
    return {
        # The page uses the ID to avoid showing an event twice, for example
        # one that arrives live just as the page reloads after a reconnect.
        "id": event.id,
        "kind": event.kind,
        "repository": repository_display_name,
        "title": event.title,
        "occurredAt": to_json_time(event.occurred_at),
    }


def serialize_note(note: ProgressNote) -> dict[str, Any]:
    """One message from the developer, as the page's updates list shows it.

    The author is a GitHub username for a note from an /update comment; the
    comment's ID stays on the server, like other GitHub IDs.
    """
    return {
        "id": note.id,
        "body": note.body,
        "author": note.author,
        "createdAt": to_json_time(note.created_at),
    }


def serialize_repository(repository: Repository) -> dict[str, Any]:
    """One part of the project, with the state of its automated checks (null until CI reports)."""
    return {"displayName": repository.display_name, "checks": repository.checks_state}


def serialize_playground(project: Project, repositories: Sequence[Repository]) -> dict[str, Any] | None:
    """Where a playground's visitors open an issue; None for every other project.

    A playground has one repository; if it had more, the first in page order
    is used. full_name was checked against OWNER/NAME when it was connected
    (repositories.check_full_name), so it's safe in a URL path.
    """
    if not project.is_playground or not repositories:
        return None
    repository_url = f"https://github.com/{repositories[0].full_name}"
    return {
        "repositoryUrl": repository_url,
        "newIssueUrl": f"{repository_url}/issues/new?template={PLAYGROUND_ISSUE_TEMPLATE}",
    }


def serialize_status_page(
    project: Project,
    *,
    repositories: Sequence[Repository],
    milestones: Sequence[Milestone],
    notes: Sequence[ProgressNote],
    activity: Sequence[tuple[ActivityEvent, str]],
) -> dict[str, Any]:
    """Build the page's data from loaded rows.

    notes are the newest first; activity pairs each event with its
    repository's display name.
    """
    # Projects have no updated_at column (schema v1): "last updated" is the
    # newest thing the client can see. The project's creation time is the
    # fallback, so updatedAt is never null; render.js throws on a missing time.
    candidates = [
        project.created_at,
        *(event.occurred_at for event, _ in activity),
        *(note.created_at for note in notes),
    ]

    return {
        "slug": project.slug,
        "name": project.name,
        "summary": project.summary,
        "status": project.status,
        "updatedAt": to_json_time(max(candidates)),
        "repositories": [serialize_repository(repository) for repository in repositories],
        "milestones": [{"title": milestone.title, "state": milestone.state} for milestone in milestones],
        "notes": [serialize_note(note) for note in notes],
        "activity": [serialize_activity(event, display_name) for event, display_name in activity],
        "playground": serialize_playground(project, repositories),
    }


def load_status_page(session: Session, slug: str) -> dict[str, Any] | None:
    """Return the status page data for the project with slug, or None if there's no such project."""
    project = session.scalar(select(Project).where(Project.slug == slug))
    if project is None:
        return None

    repositories = _load_repositories(session, project.id)
    milestones = session.scalars(
        select(Milestone).where(Milestone.project_id == project.id).order_by(Milestone.position, Milestone.id)
    ).all()
    notes = _load_notes(session, project.id)
    activity_query = (
        select(ActivityEvent, Repository.display_name)
        .join(Repository, ActivityEvent.repository_id == Repository.id)
        .where(Repository.project_id == project.id)
        .order_by(ActivityEvent.occurred_at.desc(), ActivityEvent.id.desc())
        .limit(ACTIVITY_LIMIT)
    )
    if project.is_playground:
        activity_query = activity_query.where(ActivityEvent.occurred_at >= datetime.now(UTC) - PLAYGROUND_WINDOW)
    activity_rows = session.execute(activity_query).all()

    return serialize_status_page(
        project,
        repositories=repositories,
        milestones=milestones,
        notes=notes,
        activity=[(event, display_name) for event, display_name in activity_rows],
    )


def load_live_update(
    session: Session, repository_id: int, stored: Sequence[ActivityEvent], *, notes_changed: bool = False
) -> tuple[str, dict[str, Any]]:
    """Return the project's slug, and what its open pages need after a delivery for this repository.

    The update holds the new activity, if any, and all of the project's
    repositories, because a delivery can change a repository's checks
    without adding activity (a workflow run that has only started). When
    the developer's notes changed, it also holds all of them, as the page
    loads them: an edit or a removal then needs no merging on the page.
    """
    repository = session.get(Repository, repository_id)
    if repository is None:
        raise LookupError(f"No repository with ID {repository_id}.")
    slug = session.scalar(select(Project.slug).where(Project.id == repository.project_id))
    if slug is None:
        raise LookupError(f"Repository {repository_id} has no project.")

    update: dict[str, Any] = {
        "activity": [serialize_activity(event, repository.display_name) for event in stored],
        "repositories": [serialize_repository(each) for each in _load_repositories(session, repository.project_id)],
    }
    if notes_changed:
        update["notes"] = [serialize_note(note) for note in _load_notes(session, repository.project_id)]
    return slug, update


def _load_notes(session: Session, project_id: int) -> Sequence[ProgressNote]:
    """The project's newest notes, newest first, up to NOTE_LIMIT.

    Not the progress_notes relationship: it loads them all, oldest first,
    and the list only grows.
    """
    return session.scalars(
        select(ProgressNote)
        .where(ProgressNote.project_id == project_id)
        .order_by(ProgressNote.created_at.desc(), ProgressNote.id.desc())
        .limit(NOTE_LIMIT)
    ).all()


def _load_repositories(session: Session, project_id: int) -> Sequence[Repository]:
    """The project's repositories, in the order the page lists them."""
    return session.scalars(
        select(Repository).where(Repository.project_id == project_id).order_by(Repository.display_name, Repository.id)
    ).all()
