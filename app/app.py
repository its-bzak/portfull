from pathlib import Path

import click
from flask import Flask, Response

# The frontend is plain static files in web/ (no build step). Serving them from
# the site root keeps the page, the future API and the future Socket.IO
# connection on one origin, and keeps asset URLs identical to a plain static
# server (/styles.css, /index.js).
WEB_DIR = Path(__file__).resolve().parent.parent / "web"

app = Flask(__name__, static_folder=WEB_DIR, static_url_path="")


@app.get("/")
def status_page() -> Response:
    """Serve the client-facing status page (renders demo data until the API exists)."""
    return app.send_static_file("index.html")


@app.cli.command("seed-demo")
def seed_demo_command() -> None:
    """Add the Acme Bakery demo project to the database (safe to run again)."""
    # Imported here, not at the top of the file: the status page must start
    # on machines without a database or the ODBC driver (see CLAUDE.md).
    from sqlalchemy.orm import Session

    from database import DatabaseConfigError, get_engine
    from seed import seed_demo_project

    try:
        engine = get_engine()
    except DatabaseConfigError as error:
        raise click.ClickException(str(error)) from error

    with Session(engine) as session, session.begin():
        added = seed_demo_project(session)

    if added:
        click.echo("Added the Acme Bakery demo project.")
    else:
        click.echo("The Acme Bakery demo project already exists; nothing changed.")
