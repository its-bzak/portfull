"""Smoke tests for serving the static frontend from Flask."""

import pytest
from flask.testing import FlaskClient

from app import app


@pytest.fixture
def client() -> FlaskClient:
    app.config.update(TESTING=True)
    return app.test_client()


def test_root_redirects_to_the_demo_project(client: FlaskClient) -> None:
    response = client.get("/")

    assert response.status_code == 302
    assert response.headers["Location"] == "/projects/acme-bakery"


@pytest.mark.parametrize("slug", ["acme-bakery", "a-project-that-may-not-exist"])
def test_status_page_is_served_for_any_project_slug(client: FlaskClient, slug: str) -> None:
    # The page route never checks the database; the API says whether the
    # project exists, so the page also loads where there's no database.
    response = client.get(f"/projects/{slug}")

    assert response.status_code == 200
    assert response.mimetype == "text/html"
    body = response.get_data(as_text=True)
    assert 'id="activity-feed"' in body
    assert 'type="module"' in body


def test_page_assets_use_absolute_paths(client: FlaskClient) -> None:
    # Relative paths would resolve under /projects/ and break the page.
    body = client.get("/projects/acme-bakery").get_data(as_text=True)

    assert 'src="/index.js"' in body
    assert 'href="/styles.css"' in body


def test_entry_script_is_served_as_javascript(client: FlaskClient) -> None:
    # Browsers refuse to run ES modules served with a non-JavaScript MIME type.
    # On Windows the registry can map .js to text/plain, so guard against it.
    response = client.get("/index.js")

    assert response.status_code == 200
    assert response.mimetype == "text/javascript"


def test_stylesheet_is_served_as_css(client: FlaskClient) -> None:
    response = client.get("/styles.css")

    assert response.status_code == 200
    assert response.mimetype == "text/css"


def test_unknown_path_returns_404(client: FlaskClient) -> None:
    response = client.get("/does-not-exist.html")

    assert response.status_code == 404
