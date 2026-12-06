"""Finding and removing activity that shouldn't be on a status page.

Anyone with a GitHub account can add activity to the Playground by opening an
issue, so its titles may need removing (docs/playground.md). The MVP has no
sign-in, so a developer does it with `flask list-activity` and
`flask remove-activity`. Nothing here calls GitHub: deleting the issue itself
is a separate step, done with `gh issue delete`.

A removal reaches open pages only when they reload or reconnect: the command
runs in its own process, which can't reach the server's Socket.IO
connections without a message queue.
"""

import unicodedata
from collections.abc import Collection
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from models import ActivityEvent, Project, Repository

# How far back list_activity can look: a year is plenty for moderation, and a
# bound keeps the window's start far from datetime's limits.
MAX_HOURS = 366 * 24


class ModerationError(ValueError):
    """The request can't be carried out; the message tells the developer why."""


def list_activity(session: Session, project_slug: str, hours: int) -> list[ActivityEvent]:
    """Return the project's activity from the last `hours` hours, newest first.

    The window uses occurred_at, as the Playground's page does, so the list
    matches what visitors can see.
    """
    if session.scalar(select(Project.id).where(Project.slug == project_slug)) is None:
        raise ModerationError(f'There is no project "{project_slug}".')

    since = datetime.now(UTC) - timedelta(hours=hours)
    return list(
        session.scalars(
            select(ActivityEvent)
            .join(Repository)
            .join(Project)
            .where(Project.slug == project_slug, ActivityEvent.occurred_at >= since)
            .order_by(ActivityEvent.occurred_at.desc(), ActivityEvent.id.desc())
        )
    )


def remove_activity(session: Session, ids: Collection[int]) -> list[ActivityEvent]:
    """Delete the activity events with these IDs and return them. The caller commits.

    All or nothing: if any ID is unknown, nothing is deleted, so a mistyped
    ID can be corrected and the command run again as it was.
    """
    wanted = set(ids)
    events = list(
        session.scalars(select(ActivityEvent).where(ActivityEvent.id.in_(wanted)).order_by(ActivityEvent.id))
    )
    unknown = sorted(wanted - {event.id for event in events})
    if unknown:
        listed = ", ".join(str(event_id) for event_id in unknown)
        raise ModerationError(f"No activity has the ID {listed}; nothing was removed.")

    for event in events:
        session.delete(event)
    session.flush()
    return events


def printable(text: str) -> str:
    """Return text that is safe to print to a terminal.

    Titles come from GitHub, written by anyone. A control character such as
    ESC can start a terminal escape sequence (clearing the screen, rewriting
    earlier lines), and format characters such as U+202E reverse how the
    text reads. Each is shown as its escape, such as \\x1b, so the developer
    sees it instead of the terminal acting on it.
    """
    return "".join(
        character.encode("unicode_escape").decode("ascii")
        if unicodedata.category(character).startswith("C")
        else character
        for character in text
    )


def describe(event: ActivityEvent) -> str:
    """One line for the terminal: ID, time (UTC), kind and the title, made printable."""
    return f"{event.id:>8}  {event.occurred_at:%Y-%m-%d %H:%M} UTC  {event.kind:<16}  {printable(event.title)}"
