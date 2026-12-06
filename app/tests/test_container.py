"""Checks on the Docker build files that need no Docker: what the image may
contain, and how it runs the app."""

import json
from fnmatch import fnmatchcase
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]


def dockerignore_patterns() -> list[str]:
    lines = (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    return [line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#")]


def is_excluded(path: str, patterns: list[str]) -> bool:
    """Whether .dockerignore keeps `path` out of the build context.

    An approximation of Docker's rules: the last matching pattern wins, `!`
    re-includes, and a pattern that matches a directory also covers
    everything in it. fnmatch's `*` also matches "/", where Docker's doesn't;
    with the patterns in this .dockerignore that changes no result.
    """
    parts = path.split("/")
    prefixes = ["/".join(parts[:end]) for end in range(1, len(parts) + 1)]
    excluded = False
    for pattern in patterns:
        include = pattern.startswith("!")
        pattern = pattern.removeprefix("!").strip("/")
        if any(fnmatchcase(prefix, pattern) for prefix in prefixes):
            excluded = not include
    return excluded


@pytest.mark.parametrize(
    "path",
    [
        ".env",
        ".env.azure",
        "app/.env",
        "web/.env.local",
        ".venv/Scripts/python.exe",
        "app/venv/Lib/site-packages/flask/__init__.py",
        ".git/config",
        "app/tests/test_api.py",
        "app/__pycache__/app.cpython-314.pyc",
        "docs/setup.md",
        "migrations/env.py",
    ],
)
def test_secrets_and_local_files_stay_out_of_the_image(path: str) -> None:
    assert is_excluded(path, dockerignore_patterns())


@pytest.mark.parametrize("path", ["app/app.py", "app/requirements.txt", "web/index.html", "web/api.js"])
def test_the_app_and_frontend_are_in_the_build_context(path: str) -> None:
    assert not is_excluded(path, dockerignore_patterns())


def docker_command() -> list[str]:
    lines = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8").splitlines()
    [command] = [line.removeprefix("CMD ") for line in lines if line.startswith("CMD ")]
    return json.loads(command)  # the exec form, a JSON array


def test_the_image_runs_one_gunicorn_worker() -> None:
    # Flask-SocketIO can't share connections across worker processes.
    command = docker_command()

    assert command[0] == "gunicorn"
    assert command[command.index("--workers") + 1] == "1"
    assert command[-1] == "app:app"
