"""POST /webhooks/github: where GitHub delivers repository activity.

The route stays thin: github_events.py knows GitHub's format, deliveries.py
the database, and live.py the open status pages. The order of the checks matters. Nothing is
parsed, and nothing touches the database, until the signature over the raw
body is verified (CLAUDE.md §10).
"""

import json
import os
import re
from datetime import UTC, datetime
from time import perf_counter
from uuid import UUID

from flask import Blueprint, Response, current_app, jsonify, request
from sqlalchemy.exc import SQLAlchemyError

# Used as database.<name>, looked up on each request, so tests can replace
# get_session() with a session that's rolled back.
import database
import live
from deliveries import record_delivery
from github_events import PayloadError, translate_event, verify_signature

webhooks = Blueprint("webhooks", __name__)

# GitHub's event names are lower case with underscores. Anything else is
# refused rather than stored and logged. 100 is the width of the column.
EVENT_NAME = re.compile(r"[a-z0-9_]{1,100}")


@webhooks.post("/webhooks/github")
def receive_github_webhook() -> tuple[Response, int]:
    """Verify, deduplicate, store and publish one delivery; always answer with JSON."""
    started = perf_counter()
    secret = os.environ.get("GITHUB_WEBHOOK_SECRET", "").strip()
    if not secret:
        # Fail closed: without a secret, no delivery can be trusted.
        current_app.logger.error("GITHUB_WEBHOOK_SECRET is not set; refusing webhook deliveries.")
        return _error("webhooks are not configured on this server", 500)

    # The raw bytes GitHub signed; over MAX_CONTENT_LENGTH this raises a 413.
    body = request.get_data()
    if not verify_signature(secret, body, request.headers.get("X-Hub-Signature-256")):
        current_app.logger.warning("Rejected a webhook delivery: missing or invalid signature.")
        return _error("invalid signature", 401)

    delivery_id = _parse_uuid(request.headers.get("X-GitHub-Delivery", ""))
    if delivery_id is None:
        return _error("X-GitHub-Delivery must be a UUID", 400)
    event = request.headers.get("X-GitHub-Event", "")
    if not EVENT_NAME.fullmatch(event):
        return _error("X-GitHub-Event is missing or not an event name", 400)
    if request.mimetype != "application/json":
        return _error("set the webhook's content type to application/json", 415)
    try:
        payload = json.loads(body)  # the same bytes the signature covers
    except ValueError:  # invalid JSON or invalid UTF-8
        return _error("body is not valid JSON", 400)
    if not isinstance(payload, dict):
        return _error("body is not a JSON object", 400)

    action = payload.get("action")
    try:
        translation = translate_event(event, payload, datetime.now(UTC))
    except PayloadError as error:
        current_app.logger.warning(
            "Webhook delivery %s (%s %r) has an unexpected payload: %s", delivery_id, event, action, error
        )
        return _error(f"unexpected payload: {error}", 400)

    try:
        with database.get_session() as session:
            result = record_delivery(session, delivery_id, event, translation)
            session.commit()
            # Only after the commit: a page that reloads then shows the same
            # data. It never raises; see live.publish_delivery().
            live.publish_delivery(session, result)
    except database.DatabaseConfigError as error:
        # The message never contains DATABASE_URL, which holds the password.
        current_app.logger.error("Webhook delivery %s not stored: %s", delivery_id, error)
        return _error("the database is not configured", 500)
    except SQLAlchemyError:
        # Nothing was committed, so redelivering it from GitHub will work.
        current_app.logger.exception("Webhook delivery %s not stored: database error.", delivery_id)
        return _error("database error", 500)

    # The time covers verifying, storing and publishing; GitHub waits about
    # 10 seconds for the answer.
    current_app.logger.info(
        "Webhook delivery %s (%s %r): %s%s%s in %.0f ms",
        delivery_id,
        event,
        action,
        result.status,
        f" ({result.reason})" if result.reason else "",
        ", notes changed" if result.notes_changed else "",
        (perf_counter() - started) * 1000,
    )
    if result.status == "duplicate":
        return jsonify(status="duplicate"), 200
    if result.status == "ignored":
        # A 2xx, so GitHub's delivery log shows it as delivered, with the reason.
        return jsonify(status="ignored", reason=result.reason), 200
    return jsonify(status="stored", activity=len(result.stored)), 200


def _parse_uuid(value: str) -> UUID | None:
    try:
        return UUID(value)
    except ValueError:
        return None


def _error(message: str, status: int) -> tuple[Response, int]:
    return jsonify(error=message), status
