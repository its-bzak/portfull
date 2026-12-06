"""The demo projects, written into the database.

- Acme Bakery: a client project, as a developer would set one up. The seed
  adds the project, its milestones, and a few messages from the developer
  (on a real project, /update comments on GitHub write those). Its wording
  matches web/demo-data.js, the sample data shown without a database.
- The Playground: a public demo where anyone opens an issue on its GitHub
  repository and watches it appear on the page (docs/playground.md). Its
  page explains how to try it, so the seed adds only the project.

Neither seed adds repositories or activity; those come from real GitHub
repositories when they are connected. Neither adds next steps: the page no
longer shows them.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from models import Milestone, ProgressNote, Project

DEMO_PROJECT_SLUG = "acme-bakery"

DEMO_MILESTONES = [
    ("Design", "done"),
    ("Menu pages", "done"),
    ("Online ordering", "in_progress"),
    ("Payments", "upcoming"),
    ("Launch", "upcoming"),
]

# A placeholder GitHub username, as an /update comment's note would show.
DEMO_NOTE_AUTHOR = "jordan-dev"

# Newest first: how long before the seed runs each was posted, and its text.
DEMO_NOTES = [
    (
        timedelta(days=1, hours=1),
        "The online ordering form is nearly ready and is being reviewed now. "
        "Next we connect card payments, so customers can pay when they order.",
    ),
    (
        timedelta(days=3),
        "The menu pages are live! Every dish has its photo and price, and the whole menu works on phones too.",
    ),
    (
        timedelta(days=6),
        "A heads-up: the mobile app's sign-in screen has a bug on some Android phones. "
        "It doesn't affect the website, and the fix is planned for next week.",
    ),
    (
        timedelta(days=10),
        "We've started on online ordering.\nFirst the order form, then the kitchen's view of incoming orders.",
    ),
    (
        timedelta(days=14),
        "The designs are signed off. Thank you for the quick feedback! Next we build the menu pages.",
    ),
    (
        timedelta(days=18),
        "Welcome! This page shows how your project is going. "
        "I'll post an update here each time a stage moves forward.",
    ),
]

PLAYGROUND_PROJECT_SLUG = "playground"


def seed_demo_project(session: Session) -> bool:
    """Add the Acme Bakery demo project unless a project with its slug exists.

    Returns True if the project was added. An existing project is left as it
    is, so running the seed again never overwrites notes written since. The
    caller commits.
    """
    if _project_exists(session, DEMO_PROJECT_SLUG):
        return False

    now = datetime.now(UTC)
    session.add(
        Project(
            slug=DEMO_PROJECT_SLUG,
            name="Acme Bakery",
            summary="New website with online ordering",
            status="on_track",
            milestones=[
                Milestone(position=position, title=title, state=state)
                for position, (title, state) in enumerate(DEMO_MILESTONES, start=1)
            ],
            progress_notes=[
                ProgressNote(body=body, author=DEMO_NOTE_AUTHOR, created_at=now - age) for age, body in DEMO_NOTES
            ],
        )
    )
    return True


def seed_playground_project(session: Session) -> bool:
    """Add the Playground project unless a project with its slug exists.

    Returns True if the project was added; an existing project is left as it
    is. It has no milestones or notes: its page hides Progress and the
    developer's updates, and its "Try it live" text explains it. The caller
    commits, then connects the playground repository with `flask connect-repo`.
    """
    if _project_exists(session, PLAYGROUND_PROJECT_SLUG):
        return False

    session.add(
        Project(
            slug=PLAYGROUND_PROJECT_SLUG,
            name="Portfull Playground",
            summary="Open an issue on GitHub and watch it appear here, live",
            status="on_track",
            is_playground=True,
        )
    )
    return True


def _project_exists(session: Session, slug: str) -> bool:
    return session.scalar(select(Project.id).where(Project.slug == slug)) is not None
