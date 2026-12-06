import logging
from collections.abc import Callable
from pathlib import Path

import click
from flask import Flask, Response, redirect, url_for
from sqlalchemy.orm import Session

# Importing these loads SQLAlchemy but not pyodbc, which only
# database.get_engine() loads, on first use. So the status page still starts
# on machines without a database or the ODBC driver (see CLAUDE.md).
import database
from api import api
from live import socketio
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


@app.cli.command("connect-repo")
@click.argument("full_name", metavar="OWNER/NAME")
@click.option(
    "--github-id",
    type=click.IntRange(min=1),
    required=True,
    help="The repository's numeric ID: the id field at https://api.github.com/repos/OWNER/NAME.",
)
@click.option("--display-name", required=True, help='The name the client sees, for example "Website".')
@click.option(
    "--project", "project_slug", default=DEMO_PROJECT_SLUG, show_default=True, help="The project's slug."
)
def connect_repo_command(full_name: str, github_id: int, display_name: str, project_slug: str) -> None:
    """Connect a GitHub repository to a project, so its webhook deliveries are stored."""
    try:
        # Checked first, so a typo is reported without needing the database.
        check_full_name(full_name)
        check_display_name(display_name)
        session = database.get_session()
    except (ConnectRepositoryError, database.DatabaseConfigError) as error:
        raise click.ClickException(str(error)) from error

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
        session.commit()

    click.echo(message)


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
