"""Connecting a GitHub repository to a project.

Webhooks are only stored for connected repositories. The MVP has no sign-in,
so a developer connects them with `flask connect-repo`. Nothing here calls
GitHub: the developer supplies the repository's numeric ID. The backfill
feature will look the ID up itself and load the repository's history.
"""

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from models import Project, Repository

# Owner names use letters, digits and hyphens (plus underscores for Enterprise
# Managed Users); repository names also allow dots. This checks the form only;
# GitHub isn't asked whether the repository exists.
FULL_NAME = re.compile(r"[A-Za-z0-9_-]+/[A-Za-z0-9._-]+")
FULL_NAME_MAX_LENGTH = 200  # repositories.full_name
DISPLAY_NAME_MAX_LENGTH = 100  # repositories.display_name


class ConnectRepositoryError(ValueError):
    """The repository can't be connected; the message tells the developer why."""


def check_full_name(full_name: str) -> str:
    """Return full_name if it's in the OWNER/NAME form; otherwise raise ConnectRepositoryError."""
    if len(full_name) > FULL_NAME_MAX_LENGTH or not FULL_NAME.fullmatch(full_name):
        raise ConnectRepositoryError(f'"{full_name}" is not in the form OWNER/NAME, for example octo-org/website.')
    return full_name


def check_display_name(display_name: str) -> str:
    """Return the display name without surrounding spaces, if it fits its column."""
    name = display_name.strip()
    if not name:
        raise ConnectRepositoryError("The display name can't be blank.")
    # NVARCHAR counts UTF-16 code units, so an emoji counts as two.
    if len(name.encode("utf-16-le")) // 2 > DISPLAY_NAME_MAX_LENGTH:
        raise ConnectRepositoryError(f"The display name is longer than {DISPLAY_NAME_MAX_LENGTH} characters.")
    return name


def connect_repository(
    session: Session, *, full_name: str, github_id: int, display_name: str, project_slug: str
) -> Repository:
    """Add a repository to the project with project_slug. The caller commits.

    Webhooks are matched on github_id, which survives renames and transfers,
    so it must not be connected already, to this project or another.
    """
    full_name = check_full_name(full_name)
    display_name = check_display_name(display_name)
    if github_id < 1:
        raise ConnectRepositoryError("The GitHub ID must be a positive number.")

    project = session.scalar(select(Project).where(Project.slug == project_slug))
    if project is None:
        raise ConnectRepositoryError(
            f'There is no project "{project_slug}". '
            "To add a demo project, run `flask --app app/app.py seed-demo` (Acme Bakery) "
            "or `flask --app app/app.py seed-playground` (the Playground)."
        )
    existing = session.scalar(select(Repository).where(Repository.github_id == github_id))
    if existing is not None:
        raise ConnectRepositoryError(
            f'GitHub ID {github_id} is already connected: {existing.full_name}, shown as "{existing.display_name}" '
            f'in project "{existing.project.slug}".'
        )

    repository = Repository(project=project, github_id=github_id, full_name=full_name, display_name=display_name)
    session.add(repository)
    session.flush()
    return repository
