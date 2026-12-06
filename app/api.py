"""The JSON API behind the status page: GET /api/projects/<slug>.

Public and read-only, like the page itself (there's no sign-in in the MVP).
The route stays thin: status_page.py reads and shapes the data.
"""

from typing import Any

from flask import Blueprint, Response, current_app, jsonify
from sqlalchemy.exc import SQLAlchemyError

# Used as database.<name>, looked up on each request, so tests can replace
# get_session() with a session that's rolled back (CLAUDE.md §11).
import database
from models import Project
from status_page import load_status_page

api = Blueprint("api", __name__, url_prefix="/api")

SLUG_MAX_LENGTH = Project.__table__.c.slug.type.length


@api.get("/projects/<slug>")
def get_project(slug: str) -> tuple[Response, int]:
    """Return everything the project's status page shows."""
    if len(slug) > SLUG_MAX_LENGTH:
        return _json({"error": "project not found"}, 404)  # no project can have this slug

    try:
        with database.get_session() as session:
            page = load_status_page(session, slug)
    except database.DatabaseConfigError:
        # Expected on a machine without a database: the page then shows its
        # sample data. The code tells this apart from a proxy's own 503 (a
        # host's proxy can answer 503 while the app is down or starting),
        # which must not.
        return _json({"error": "the database is not configured", "code": "database_not_configured"}, 503)
    except SQLAlchemyError:
        current_app.logger.exception("Couldn't load project %r: database error.", slug)
        return _json({"error": "database error"}, 500)

    if page is None:
        return _json({"error": "project not found"}, 404)
    return _json(page, 200)


def _json(body: dict[str, Any], status: int) -> tuple[Response, int]:
    response = jsonify(body)
    # Progress changes as work happens; never show a cached copy.
    response.headers["Cache-Control"] = "no-store"
    return response, status
