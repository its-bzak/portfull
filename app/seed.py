"""The demo projects, written into the database.

- Acme Bakery: a client project, as a developer would set one up. The seed
  adds the part a developer writes by hand: the project, its milestones, the
  latest progress note and the next steps. Its wording matches
  web/demo-data.js, the sample data shown without a database.
- The Playground: a public demo where anyone opens an issue on its GitHub
  repository and watches it appear on the page (docs/playground.md). Its
  note and next steps explain how to try it.

Neither seed adds repositories or activity; those come from real GitHub
repositories when they are connected.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from models import Milestone, NextStep, ProgressNote, Project

DEMO_PROJECT_SLUG = "acme-bakery"

DEMO_MILESTONES = [
    ("Design", "done"),
    ("Menu pages", "done"),
    ("Online ordering", "in_progress"),
    ("Payments", "upcoming"),
    ("Launch", "upcoming"),
]

DEMO_NEXT_STEPS = [
    "Connect card payments to the ordering form",
    "Fix the sign-in screen in the mobile app",
    "Add a photo gallery to the menu pages",
    "Review everything together before launch",
]

PLAYGROUND_PROJECT_SLUG = "playground"

PLAYGROUND_NEXT_STEPS = [
    "Open an issue on the playground repository",
    "Watch it appear under Recent activity",
    "See it resolved when the bot closes it",
]


def seed_demo_project(session: Session) -> bool:
    """Add the Acme Bakery demo project unless a project with its slug exists.

    Returns True if the project was added. An existing project is left as it
    is, so running the seed again never overwrites notes written since. The
    caller commits.
    """
    if _project_exists(session, DEMO_PROJECT_SLUG):
        return False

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
                ProgressNote(
                    body=(
                        "The online ordering form is nearly ready and is being reviewed now. "
                        "Next we connect card payments, so customers can pay when they order."
                    ),
                    author="Jordan, your developer",
                )
            ],
            next_steps=[
                NextStep(position=position, title=title) for position, title in enumerate(DEMO_NEXT_STEPS, start=1)
            ],
        )
    )
    return True


def seed_playground_project(session: Session) -> bool:
    """Add the Playground project unless a project with its slug exists.

    Returns True if the project was added; an existing project is left as it
    is. It has no milestones: its page hides the Progress block. The caller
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
            progress_notes=[
                ProgressNote(
                    body=(
                        "This is Portfull's playground. Everything under Recent activity comes straight "
                        "from GitHub: each issue opened on the playground repository arrives by webhook "
                        "and appears here as it happens, with nothing staged. Only the last 24 hours "
                        "are shown."
                    ),
                    author="Portfull",
                )
            ],
            next_steps=[
                NextStep(position=position, title=title)
                for position, title in enumerate(PLAYGROUND_NEXT_STEPS, start=1)
            ],
        )
    )
    return True


def _project_exists(session: Session, slug: str) -> bool:
    return session.scalar(select(Project.id).where(Project.slug == slug)) is not None
