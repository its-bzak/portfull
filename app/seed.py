"""The Acme Bakery demo project, written into the database.

The seed adds the part of the demo a developer writes by hand: the project,
its milestones, the latest progress note and the next steps. It adds no
repositories or activity; those come from real GitHub repositories when they
are connected.

The wording matches web/demo-data.js, which the status page shows until the
API exists.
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


def seed_demo_project(session: Session) -> bool:
    """Add the Acme Bakery demo project unless a project with its slug exists.

    Returns True if the project was added. An existing project is left as it
    is, so running the seed again never overwrites notes written since. The
    caller commits.
    """
    existing = session.scalar(select(Project.id).where(Project.slug == DEMO_PROJECT_SLUG))
    if existing is not None:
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
