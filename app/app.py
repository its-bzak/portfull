import logging
import os
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import click
from flask import Flask, Response, redirect, url_for
from sqlalchemy import select
from sqlalchemy.orm import Session

# Importing these loads SQLAlchemy but not pyodbc, which only
# database.get_engine() loads, on first use. So the status page still starts
# on machines without a database or the ODBC driver (see CLAUDE.md).
import database
from api import api
from backfill import (
    BackfillError,
    BackfillPlan,
    BackfillResult,
    fetch_history,
    fetch_repository,
    store_history,
    translate_history,
)
from github_api import GitHubApiError, GitHubClient
from live import socketio
from models import Repository
from moderation import MAX_HOURS, ModerationError, describe, list_activity, remove_activity
from repositories import ConnectRepositoryError, check_display_name, check_full_name, connect_repository
from seed import DEMO_PROJECT_SLUG, PLAYGROUND_PROJECT_SLUG, seed_demo_project, seed_playground_project
from webhooks import webhooks

REPO_ROOT = Path(__file__).resolve().parent.parent
# The frontend is plain static files in web/ (no build step). Serving them from
# the site root keeps the page, the API and the Socket.IO connection on one
# origin, and keeps asset URLs absolute (/styles.css, /index.js), so they work
# from any page path, such as /projects/<slug>.
WEB_DIR = REPO_ROOT / "web"

app = Flask(__name__, static_folder=WEB_DIR, static_url_path="")
# GitHub caps webhook payloads at 25 MB, so a larger body isn't a delivery;
# Flask refuses it with 413 before reading it into memory.
app.config["MAX_CONTENT_LENGTH"] = 25 * 1024 * 1024
# Delivery outcomes and their timings are logged at INFO. Flask's logger
# otherwise inherits WARNING, so under gunicorn they never reached the logs.
app.logger.setLevel(logging.INFO)
app.register_blueprint(webhooks)
app.register_blueprint(api)
socketio.init_app(app)


@app.get("/")
def home() -> Response:
    """Send visitors to the demo project, the MVP's one public status page."""
    return redirect(url_for("status_page", slug=DEMO_PROJECT_SLUG))


@app.get("/projects/<slug>")
def status_page(slug: str) -> Response:
    """Serve a project's client-facing status page.

    index.js reads the slug from the URL and loads the project from the API.
    Any slug gets the page, without touching the database, so the page still
    loads with no database; whether the project exists is the API's answer.
    """
    return app.send_static_file("index.html")


@app.cli.command("seed-demo")
def seed_demo_command() -> None:
    """Add the Acme Bakery demo project to the database (safe to run again)."""
    _run_seed(seed_demo_project, "the Acme Bakery demo project")


@app.cli.command("seed-playground")
def seed_playground_command() -> None:
    """Add the Playground project to the database (safe to run again)."""
    _run_seed(seed_playground_project, f'the Playground project ("{PLAYGROUND_PROJECT_SLUG}")')


def _open_session() -> Session:
    """A database session, or a message saying what to set up instead of a traceback."""
    try:
        return database.get_session()
    except database.DatabaseConfigError as error:
        raise click.ClickException(str(error)) from error


def _run_seed(seed: Callable[[Session], bool], description: str) -> None:
    session = _open_session()
    with session:
        added = seed(session)
        session.commit()

    if added:
        click.echo(f"Added {description}.")
    else:
        click.echo(f"{description[0].upper()}{description[1:]} already exists; nothing changed.")


def _github_client() -> GitHubClient:
    """A client for GitHub's REST API, with GITHUB_TOKEN if it's set (it's optional for public repositories)."""
    return GitHubClient(os.environ.get("GITHUB_TOKEN"))


@app.cli.command("connect-repo")
@click.argument("full_name", metavar="OWNER/NAME")
@click.option(
    "--github-id",
    type=click.IntRange(min=1),
    help="The repository's numeric ID. Looked up on GitHub when left out.",
)
@click.option("--display-name", required=True, help='The name the client sees, for example "Website".')
@click.option(
    "--project", "project_slug", default=DEMO_PROJECT_SLUG, show_default=True, help="The project's slug."
)
@click.option("--backfill", "backfill", is_flag=True, help="Also load the repository's recent history from GitHub.")
def connect_repo_command(
    full_name: str, github_id: int | None, display_name: str, project_slug: str, backfill: bool
) -> None:
    """Connect a GitHub repository to a project, so its webhook deliveries are stored."""
    try:
        # Checked first, so a typo is reported without needing the database or GitHub.
        check_full_name(full_name)
        check_display_name(display_name)
        session = database.get_session()
    except (ConnectRepositoryError, database.DatabaseConfigError) as error:
        raise click.ClickException(str(error)) from error

    # GitHub only when needed, and before the database, so its errors change nothing.
    client: GitHubClient | None = None
    plan: BackfillPlan | None = None
    if github_id is None or backfill:
        client = _github_client()
        try:
            github_repository = fetch_repository(client, full_name)
            if github_id is not None and github_id != github_repository.github_id:
                raise BackfillError(
                    f"GitHub says {github_repository.full_name} has the ID {github_repository.github_id}, "
                    f"not {github_id}."
                )
            github_id = github_repository.github_id
            full_name = github_repository.full_name  # as GitHub spells it
            if backfill:
                plan = translate_history(fetch_history(client, github_repository), datetime.now(UTC))
        except (GitHubApiError, BackfillError, ConnectRepositoryError) as error:
            raise click.ClickException(str(error)) from None

    with session:
        try:
            repository = connect_repository(
                session,
                full_name=full_name,
                github_id=github_id,
                display_name=display_name,
                project_slug=project_slug,
            )
        except ConnectRepositoryError as error:
            raise click.ClickException(str(error)) from error
        message = (
            f'Connected {repository.full_name} (GitHub ID {repository.github_id}) to "{project_slug}", '
            f'shown as "{repository.display_name}".'
        )
        result = store_history(session, repository, plan) if plan is not None else None
        session.commit()

    click.echo(message)
    if result is not None and client is not None:
        _echo_backfill(full_name, result, client)


@app.cli.command("backfill")
@click.argument("full_name", metavar="OWNER/NAME")
def backfill_command(full_name: str) -> None:
    """Load a connected repository's recent history from GitHub (safe to run again).

    Its newest pull requests, issues and CI results, and the developer's
    /update comments, as webhooks would have stored them. Pushes aren't loaded.
    """
    try:
        check_full_name(full_name)
    except ConnectRepositoryError as error:
        raise click.ClickException(str(error)) from error
    session = _open_session()
    client = _github_client()

    with session:
        try:
            github_repository = fetch_repository(client, full_name)
            # By GitHub ID, which a rename doesn't change.
            repository = session.scalar(select(Repository).where(Repository.github_id == github_repository.github_id))
            if repository is None:
                raise BackfillError(
                    f"{github_repository.full_name} (GitHub ID {github_repository.github_id}) isn't connected. "
                    "Connect and backfill it in one go: "
                    f"flask --app app/app.py connect-repo {github_repository.full_name} --display-name NAME --backfill"
                )
            history = fetch_history(client, github_repository)
        except (GitHubApiError, BackfillError, ConnectRepositoryError) as error:
            raise click.ClickException(str(error)) from None
        result = store_history(session, repository, translate_history(history, datetime.now(UTC)))
        session.commit()

    _echo_backfill(github_repository.full_name, result, client)


def _echo_backfill(full_name: str, result: BackfillResult, client: GitHubClient) -> None:
    items = "item" if result.added == 1 else "items"
    updates = "update" if result.notes_written == 1 else "updates"
    checks = f"checks {result.checks_state}" if result.checks_state else "no CI results"
    click.echo(
        f"Backfilled {full_name}: {result.added} new {items} ({result.already_stored} already there), "
        f"{result.notes_written} {updates} from the developer, {checks}."
    )
    if result.skipped:
        click.echo(f"Skipped {result.skipped} GitHub objects that couldn't be read.")
    requests = f"{client.requests_made} GitHub API {'request' if client.requests_made == 1 else 'requests'}"
    if client.authenticated:
        click.echo(f"Used {requests}.")
    else:
        click.echo(f"Used {requests} without a token; GitHub allows 60 an hour. Set GITHUB_TOKEN for 5,000.")
    # The server can't be told from this process (see moderation.py).
    click.echo("Pages already open show it when they reload or reconnect.")


@app.cli.command("list-activity")
@click.option(
    "--project", "project_slug", default=PLAYGROUND_PROJECT_SLUG, show_default=True, help="The project's slug."
)
@click.option(
    "--hours",
    type=click.IntRange(min=1, max=MAX_HOURS),
    default=24,
    show_default=True,
    help="How far back to look, by when the activity happened on GitHub.",
)
def list_activity_command(project_slug: str, hours: int) -> None:
    """List a project's recent activity with the IDs that `remove-activity` takes."""
    session = _open_session()
    with session:
        try:
            events = list_activity(session, project_slug, hours)
        except ModerationError as error:
            raise click.ClickException(str(error)) from error
        lines = [describe(event) for event in events]

    window = "the last hour" if hours == 1 else f"the last {hours} hours"
    if not lines:
        click.echo(f'No activity on "{project_slug}" in {window}.')
        return
    click.echo(f'Activity on "{project_slug}" in {window}, newest first:')
    for line in lines:
        click.echo(line)


@app.cli.command("remove-activity")
@click.argument("ids", metavar="ID...", nargs=-1, required=True, type=click.IntRange(min=1))
def remove_activity_command(ids: tuple[int, ...]) -> None:
    """Remove activity from status pages, by the IDs `list-activity` shows.

    Removes all of them or, if any ID is unknown, none.
    """
    session = _open_session()
    with session:
        try:
            events = remove_activity(session, ids)
        except ModerationError as error:
            raise click.ClickException(str(error)) from error
        # Described before the commit, which expires the deleted objects.
        lines = [describe(event) for event in events]
        session.commit()

    click.echo(f"Removed {len(lines)} {'item' if len(lines) == 1 else 'items'}:")
    for line in lines:
        click.echo(line)
    # The server can't be told from this process (see moderation.py).
    click.echo("Pages already open keep showing them until they reload or reconnect.")


if __name__ == "__main__":
    # Local development with live updates: `python app/app.py`. `flask run`
    # works too, but its server has no WebSockets, so the page falls back to
    # long-polling. Production runs gunicorn (see the Dockerfile).
    from dotenv import load_dotenv

    # By path: with none, load_dotenv() searches from this script's folder.
    load_dotenv(REPO_ROOT / ".env")
    socketio.run(app, host="127.0.0.1", port=5000, debug=True)
