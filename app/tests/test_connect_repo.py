"""Tests for `flask connect-repo` and repositories.py."""

from collections.abc import Iterator
from uuid import uuid4

import pytest
from click.testing import Result
from sqlalchemy import select
from sqlalchemy.orm import Session

import database
import models
from app import app
from conftest import FakeGitHub
from seed import DEMO_PROJECT_SLUG, seed_demo_project

# A GitHub repository ID that real repositories won't have for a long time.
TEST_GITHUB_ID = 9_000_000_000_201


def connect_repo(*args: str) -> Result:
    return app.test_cli_runner().invoke(args=["connect-repo", *args])


# ------------------------------------------------------ without a database


class TestRefusedBeforeTheDatabase:
    @pytest.fixture(autouse=True)
    def database_must_not_be_touched(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def fail() -> None:
            raise AssertionError("connect-repo touched the database")

        monkeypatch.setattr(database, "get_engine", fail)

    @pytest.mark.parametrize(
        "full_name",
        [
            "website",
            "octo-org/",
            "/website",
            "octo-org/web site",
            "octo-org/website/issues",
            "https://github.com/octo-org/website",
            "octo-org/web?site",
            "octo-org/" + "w" * 200,
        ],
    )
    def test_full_name_must_be_owner_slash_name(self, full_name: str) -> None:
        result = connect_repo(full_name, "--github-id", str(TEST_GITHUB_ID), "--display-name", "Website")

        assert result.exit_code == 1
        assert "is not in the form OWNER/NAME" in result.output
        assert "Traceback" not in result.output

    @pytest.mark.parametrize("display_name", ["", "   ", "x" * 101, "🎂" * 51])
    def test_display_name_must_fit(self, display_name: str) -> None:
        result = connect_repo("octo-org/website", "--github-id", str(TEST_GITHUB_ID), "--display-name", display_name)

        assert result.exit_code == 1
        assert "display name" in result.output

    @pytest.mark.parametrize("github_id", ["0", "-5", "twelve"])
    def test_github_id_must_be_a_positive_number(self, github_id: str) -> None:
        result = connect_repo("octo-org/website", "--github-id", github_id, "--display-name", "Website")

        assert result.exit_code == 2  # click's usage error
        assert "--github-id" in result.output

    def test_display_name_is_required(self) -> None:
        # --github-id isn't: it's looked up on GitHub when left out.
        result = connect_repo("octo-org/website", "--github-id", str(TEST_GITHUB_ID))

        assert result.exit_code == 2
        assert "Missing option '--display-name'" in result.output


@pytest.fixture
def fresh_engine_cache() -> Iterator[None]:
    # get_engine() is cached; a test that changes DATABASE_URL must clear it.
    database.get_engine.cache_clear()
    yield
    database.get_engine.cache_clear()


@pytest.mark.usefixtures("fresh_engine_cache")
def test_without_database_url_explains_what_to_do(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", " ")

    result = connect_repo("octo-org/website", "--github-id", str(TEST_GITHUB_ID), "--display-name", "Website")

    assert result.exit_code == 1
    assert "DATABASE_URL is not set" in result.output
    assert "Traceback" not in result.output


# ---------------------------------------------------------- with the database


@pytest.fixture
def project_slug(app_session: Session) -> str:
    """A new project in the rolled-back session; returns its slug."""
    slug = f"test-{uuid4().hex[:12]}"
    app_session.add(models.Project(slug=slug, name="Test project", status="on_track"))
    app_session.flush()
    return slug


def connected(session: Session, github_id: int = TEST_GITHUB_ID) -> models.Repository | None:
    return session.scalar(select(models.Repository).where(models.Repository.github_id == github_id))


@pytest.mark.database
def test_connects_the_repository_to_the_project(app_session: Session, project_slug: str) -> None:
    result = connect_repo(
        "octo-org/website",
        "--github-id", str(TEST_GITHUB_ID),
        "--display-name", "  Website  ",
        "--project", project_slug,
    )  # fmt: skip

    assert result.exit_code == 0, result.output
    assert "Connected octo-org/website" in result.output
    repository = connected(app_session)
    assert repository is not None
    assert repository.full_name == "octo-org/website"
    assert repository.display_name == "Website"  # surrounding spaces removed
    assert repository.project.slug == project_slug
    assert repository.checks_state is None  # until CI reports


@pytest.mark.database
def test_connects_to_the_demo_project_by_default(app_session: Session) -> None:
    seed_demo_project(app_session)  # no-op if the developer's database already has it
    app_session.flush()

    result = connect_repo("octo-org/website", "--github-id", str(TEST_GITHUB_ID), "--display-name", "Website")

    assert result.exit_code == 0, result.output
    repository = connected(app_session)
    assert repository is not None
    assert repository.project.slug == DEMO_PROJECT_SLUG


@pytest.mark.database
def test_unknown_project_suggests_seeding_the_demo(app_session: Session) -> None:
    result = connect_repo(
        "octo-org/website",
        "--github-id", str(TEST_GITHUB_ID),
        "--display-name", "Website",
        "--project", "no-such-project",
    )  # fmt: skip

    assert result.exit_code == 1
    assert 'There is no project "no-such-project"' in result.output
    assert "seed-demo" in result.output
    assert "seed-playground" in result.output
    assert connected(app_session) is None


@pytest.mark.database
def test_a_github_id_can_only_be_connected_once(app_session: Session, project_slug: str) -> None:
    first = connect_repo(
        "octo-org/website", "--github-id", str(TEST_GITHUB_ID), "--display-name", "Website", "--project", project_slug
    )
    again = connect_repo(
        "octo-org/site", "--github-id", str(TEST_GITHUB_ID), "--display-name", "Site", "--project", project_slug
    )

    assert first.exit_code == 0, first.output
    assert again.exit_code == 1
    assert f"GitHub ID {TEST_GITHUB_ID} is already connected: octo-org/website" in again.output
    assert "Traceback" not in again.output
    repository = connected(app_session)
    assert repository is not None
    assert repository.display_name == "Website"


# ------------------------------------------------ looking the ID up on GitHub

GITHUB_ID = 9_000_000_000_101  # octo-org/website in the recorded GitHub responses


@pytest.fixture
def no_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "")


@pytest.mark.database
@pytest.mark.usefixtures("no_token")
def test_without_a_github_id_it_is_looked_up_on_github(
    app_session: Session, project_slug: str, github: FakeGitHub
) -> None:
    result = connect_repo("Octo-Org/Website", "--display-name", "Website", "--project", project_slug)

    assert result.exit_code == 0, result.output
    assert f"Connected octo-org/website (GitHub ID {GITHUB_ID})" in result.output
    repository = connected(app_session, GITHUB_ID)
    assert repository is not None
    assert repository.full_name == "octo-org/website"  # as GitHub spells it
    assert len(github.requests) == 1  # the lookup only: no backfill was asked for
    assert "Backfilled" not in result.output


@pytest.mark.database
def test_with_a_github_id_and_no_backfill_github_isnt_asked(
    app_session: Session, project_slug: str, github: FakeGitHub
) -> None:
    result = connect_repo(
        "octo-org/website", "--github-id", str(GITHUB_ID), "--display-name", "Website", "--project", project_slug
    )

    assert result.exit_code == 0, result.output
    assert github.requests == []


@pytest.mark.database
@pytest.mark.usefixtures("no_token")
def test_a_github_id_that_isnt_githubs_is_refused(app_session: Session, project_slug: str, github: FakeGitHub) -> None:
    result = connect_repo(
        "octo-org/website", "--github-id", "5", "--display-name", "Website", "--project", project_slug, "--backfill"
    )

    assert result.exit_code == 1
    assert f"GitHub says octo-org/website has the ID {GITHUB_ID}, not 5." in result.output
    assert connected(app_session, 5) is None
    assert connected(app_session, GITHUB_ID) is None


@pytest.mark.database
@pytest.mark.usefixtures("no_token")
def test_a_repository_github_doesnt_have_is_reported(
    app_session: Session, project_slug: str, github: FakeGitHub
) -> None:
    github.not_found("/repos/octo-org/website")

    result = connect_repo("octo-org/website", "--display-name", "Website", "--project", project_slug)

    assert result.exit_code == 1
    assert "GitHub found nothing at /repos/octo-org/website" in result.output
    assert "Traceback" not in result.output
    assert connected(app_session, GITHUB_ID) is None
