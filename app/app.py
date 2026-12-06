from pathlib import Path

import click
from flask import Flask, Response

# Importing these loads SQLAlchemy but not pyodbc, which only
# database.get_engine() loads, on first use. So the status page still starts
# on machines without a database or the ODBC driver (see CLAUDE.md).
import database
from seed import seed_demo_project
from webhooks import webhooks

# The frontend is plain static files in web/ (no build step). Serving them from
# the site root keeps the page, the future API and the future Socket.IO
# connection on one origin, and keeps asset URLs identical to a plain static
# server (/styles.css, /index.js).
WEB_DIR = Path(__file__).resolve().parent.parent / "web"

app = Flask(__name__, static_folder=WEB_DIR, static_url_path="")
# GitHub caps webhook payloads at 25 MB, so a larger body isn't a delivery;
# Flask refuses it with 413 before reading it into memory.
app.config["MAX_CONTENT_LENGTH"] = 25 * 1024 * 1024
app.register_blueprint(webhooks)


@app.get("/")
def status_page() -> Response:
    """Serve the client-facing status page (renders demo data until the API exists)."""
    return app.send_static_file("index.html")


@app.cli.command("seed-demo")
def seed_demo_command() -> None:
    """Add the Acme Bakery demo project to the database (safe to run again)."""
    try:
        session = database.get_session()
    except database.DatabaseConfigError as error:
        raise click.ClickException(str(error)) from error

    with session:
        added = seed_demo_project(session)
        session.commit()

    if added:
        click.echo("Added the Acme Bakery demo project.")
    else:
        click.echo("The Acme Bakery demo project already exists; nothing changed.")
