"""Live updates over Socket.IO: one room per project, and publishing stored deliveries.

A status page connects with auth {"project": <slug>} and joins that project's
room. After the webhook route commits a delivery, publish_delivery() sends the
project's open pages what changed, built by status_page.load_live_update() in
the same shapes as GET /api/projects/<slug>, so a page never has to reload.

Nothing here parses GitHub payloads or decides what is stored, and nothing
touches the DOM: web/live.js receives the updates and web/index.js draws them.
"""

from typing import Any

from flask import current_app
from flask_socketio import ConnectionRefusedError, SocketIO, join_room
from sqlalchemy.orm import Session

# Used as status_page.<name>, looked up on each call, so tests can make
# load_live_update() fail.
import status_page
from deliveries import DeliveryResult
from models import Project

# Threading, set explicitly: pyodbc's calls block in C, so gevent couldn't make
# them cooperative. Production runs gunicorn's threaded worker, with
# simple-websocket for WebSockets; each open WebSocket holds one thread.
socketio = SocketIO(async_mode="threading")

UPDATE_EVENT = "project-update"
SLUG_MAX_LENGTH = Project.__table__.c.slug.type.length


def room_for(slug: str) -> str:
    """The room that every open status page of this project joins."""
    return f"project:{slug}"


@socketio.on("connect")
def subscribe(auth: Any = None) -> None:
    """Join the project named in the connection's auth data, or refuse the connection.

    The database isn't checked, so connecting stays fast and works without
    one: a room for a slug no project has simply never gets an update.
    Subscribing is public, like GET /api/projects/<slug>; there's no sign-in
    in the MVP.
    """
    slug = auth.get("project") if isinstance(auth, dict) else None
    if not isinstance(slug, str) or not 0 < len(slug) <= SLUG_MAX_LENGTH:
        raise ConnectionRefusedError("connect with auth {project: <slug>}")
    join_room(room_for(slug))


def publish_delivery(session: Session, result: DeliveryResult) -> None:
    """Send what a stored delivery changed to the open pages of its project.

    Call it after the commit, so a page that reloads sees the same data. It
    never raises: the delivery is stored whatever happens here, and a page
    that misses an update catches up when it reloads or reconnects.
    """
    if result.status != "stored" or result.repository_id is None:
        return
    try:
        slug, update = status_page.load_live_update(
            session, result.repository_id, result.stored, notes_changed=result.notes_changed
        )
        # socketio.emit, not flask_socketio.emit: this runs in an HTTP
        # request, outside any Socket.IO event.
        socketio.emit(UPDATE_EVENT, update, to=room_for(slug))
    except Exception:
        current_app.logger.exception("Couldn't publish the live update for repository %s.", result.repository_id)
