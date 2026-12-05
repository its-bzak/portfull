from pathlib import Path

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
