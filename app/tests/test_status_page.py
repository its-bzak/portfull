"""Tests for status_page.py: the status page's data, shaped like web/demo-data.js.

The first group builds model objects in memory, with no database. The second
runs the queries against SQL Server in the rolled-back `session`.
"""

import json
import re
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

import models
from status_page import (
    ACTIVITY_LIMIT,
    NOTE_LIMIT,
    PLAYGROUND_ISSUE_TEMPLATE,
    load_live_update,
    load_status_page,
    serialize_activity,
    serialize_note,
    serialize_playground,
    serialize_repository,
    serialize_status_page,
    to_json_time,
)

DEMO_DATA_JS = Path(__file__).resolve().parents[2] / "web" / "demo-data.js"
CREATED = datetime(2026, 11, 20, 10, 0, tzinfo=UTC)


def demo_project_keys() -> dict[str, set[str]]:
    """The keys demoProject uses in web/demo-data.js, which render.js reads.

    Returns the top-level keys under "", and the keys of the first object in
    each list under the list's name.
    """
    source = DEMO_DATA_JS.read_text(encoding="utf-8")
    source = re.sub(r"//[^\n]*", "", source)  # comments
    source = re.sub(r'"(?:[^"\\]|\\.)*"', '""', source)  # strings, which may contain "word:"
    match = re.search(r"^export const demoProject = \{\n(.*?)\n\};", source, re.DOTALL | re.MULTILINE)
    assert match, f"demoProject not found in {DEMO_DATA_JS}"
    block = match.group(1)

    keys = {"": set(re.findall(r"^ {4}(\w+):", block, re.MULTILINE))}
    for name in ("repositories", "milestones", "notes", "activity"):
        array = re.search(rf"^ {{4}}{name}: \[\n(.*?)\n {{4}}\],", block, re.DOTALL | re.MULTILINE)
        assert array, f"{name} not found in demoProject"
        first_object = re.search(r"\{(.*?)\}", array.group(1), re.DOTALL)  # an object may span lines
        assert first_object, f"{name} has no objects"
        keys[name] = set(re.findall(r"(\w+):", first_object.group(1)))
    return keys


def in_memory_page(
    *, activity_times: list[datetime] | None = None, note_times: list[datetime] | None = None
) -> dict[str, Any]:
    """Serialize a small project built in memory; no database involved."""
    project = models.Project(
        slug="acme-bakery", name="Acme Bakery", summary="New website", status="on_track", created_at=CREATED
    )
    website = models.Repository(
        github_id=9_000_000_000_101, full_name="octo-org/website", display_name="Website", checks_state="passing"
    )
    activity = [
        (
            models.ActivityEvent(
                id=index + 1,
                kind="work_saved",
                title="3 changes saved",
                occurred_at=occurred_at,
                source_key=f"push:refs/heads/main:{index}",
            ),
            "Website",
        )
        for index, occurred_at in enumerate(activity_times or [])
    ]
    notes = [
        models.ProgressNote(
            id=index + 1,
            body="Ordering is nearly ready.",
            author="octocat",
            created_at=created_at,
            github_comment_id=9_000_000_000_501 + index,
        )
        for index, created_at in enumerate([CREATED] if note_times is None else note_times)
    ]
    return serialize_status_page(
        project,
        repositories=[website],
        milestones=[models.Milestone(position=1, title="Design", state="done")],
        notes=notes,
        activity=activity,
    )


# ------------------------------------------------------ without a database


class TestToJsonTime:
    def test_formats_utc_with_z_to_the_second(self) -> None:
        assert to_json_time(datetime(2026, 12, 5, 14, 30, 15, 123456, tzinfo=UTC)) == "2026-12-05T14:30:15Z"

    def test_converts_other_offsets_to_utc(self) -> None:
        eastern = timezone(timedelta(hours=-5))

        assert to_json_time(datetime(2026, 12, 5, 9, 30, tzinfo=eastern)) == "2026-12-05T14:30:00Z"

    def test_rejects_naive_datetimes(self) -> None:
        with pytest.raises(ValueError, match="timezone-aware"):
            to_json_time(datetime(2026, 12, 5, 14, 30))


def test_activity_items_have_the_feed_shape() -> None:
    event = models.ActivityEvent(
        id=42,
        kind="feature_finished",
        title="Finished and added: Online ordering form",
        occurred_at=datetime(2026, 12, 5, 14, 30, tzinfo=UTC),
        source_key="pull_request:42:merged",
    )

    assert serialize_activity(event, "Online ordering") == {
        "id": 42,
        "kind": "feature_finished",
        "repository": "Online ordering",
        "title": "Finished and added: Online ordering form",
        "occurredAt": "2026-12-05T14:30:00Z",
    }


def test_repositories_have_the_parts_shape() -> None:
    repository = models.Repository(
        github_id=9_000_000_000_101, full_name="octo-org/website", display_name="Website", checks_state="pending"
    )

    assert serialize_repository(repository) == {"displayName": "Website", "checks": "pending"}


def test_page_data_has_every_field_the_page_reads() -> None:
    page = in_memory_page(activity_times=[datetime(2026, 12, 5, 14, 30, tzinfo=UTC)])

    assert page == {
        "slug": "acme-bakery",
        "name": "Acme Bakery",
        "summary": "New website",
        "status": "on_track",
        "updatedAt": "2026-12-05T14:30:00Z",
        "repositories": [{"displayName": "Website", "checks": "passing"}],
        "milestones": [{"title": "Design", "state": "done"}],
        "notes": [{"id": 1, "body": "Ordering is nearly ready.", "author": "octocat", "createdAt": "2026-11-20T10:00:00Z"}],
        "activity": [
            {
                "id": 1,
                "kind": "work_saved",
                "repository": "Website",
                "title": "3 changes saved",
                "occurredAt": "2026-12-05T14:30:00Z",
            }
        ],
        "playground": None,
    }


def test_keys_match_the_sample_data_the_page_renders() -> None:
    # render.js was written against demo-data.js; a key it doesn't know
    # about, or one that's missing, would leave part of the page empty.
    page = in_memory_page(activity_times=[datetime(2026, 12, 5, 14, 30, tzinfo=UTC)])
    expected = demo_project_keys()

    assert set(page) == expected[""]
    assert set(page["repositories"][0]) == expected["repositories"]
    assert set(page["milestones"][0]) == expected["milestones"]
    assert set(page["notes"][0]) == expected["notes"]
    assert set(page["activity"][0]) == expected["activity"]


@pytest.mark.parametrize(
    ("activity_times", "note_times", "expected"),
    [
        pytest.param(
            [datetime(2026, 12, 5, 14, 30, tzinfo=UTC), datetime(2026, 12, 4, 9, 0, tzinfo=UTC)],
            [datetime(2026, 12, 1, 8, 0, tzinfo=UTC)],
            "2026-12-05T14:30:00Z",
            id="newest-activity",
        ),
        pytest.param(
            [datetime(2026, 12, 4, 9, 0, tzinfo=UTC)],
            [datetime(2026, 12, 6, 8, 0, tzinfo=UTC), datetime(2026, 12, 2, 8, 0, tzinfo=UTC)],
            "2026-12-06T08:00:00Z",
            id="newer-note",
        ),
        pytest.param([], [], "2026-11-20T10:00:00Z", id="nothing-yet-uses-project-creation"),
    ],
)
def test_updated_at_is_the_newest_thing_the_client_sees(
    activity_times: list[datetime], note_times: list[datetime], expected: str
) -> None:
    assert in_memory_page(activity_times=activity_times, note_times=note_times)["updatedAt"] == expected


def test_no_notes_yet_is_an_empty_list() -> None:
    assert in_memory_page(note_times=[])["notes"] == []


def test_notes_have_the_updates_list_shape() -> None:
    note = models.ProgressNote(
        id=7,
        body="Card payments work now.\nTry an order!",
        author="octocat",
        created_at=datetime(2026, 12, 5, 14, 30, tzinfo=UTC),
        github_comment_id=9_000_000_000_501,
    )

    assert serialize_note(note) == {
        "id": 7,
        "body": "Card payments work now.\nTry an order!",
        "author": "octocat",
        "createdAt": "2026-12-05T14:30:00Z",
    }


def test_internal_fields_never_leave_the_server() -> None:
    text = json.dumps(in_memory_page(activity_times=[datetime(2026, 12, 5, 14, 30, tzinfo=UTC)]))

    for internal in ("9000000000101", "9000000000501", "octo-org/website", "push:refs/heads/main", "github", "source"):
        assert internal not in text


def playground_project() -> models.Project:
    return models.Project(slug="playground", name="Portfull Playground", status="on_track", is_playground=True)


def playground_repository(full_name: str = "its-bzak/portfull-playground") -> models.Repository:
    return models.Repository(github_id=9_000_000_000_201, full_name=full_name, display_name="Playground")


class TestSerializePlayground:
    def test_a_playground_links_to_its_repository_and_issue_form(self) -> None:
        assert serialize_playground(playground_project(), [playground_repository()]) == {
            "repositoryUrl": "https://github.com/its-bzak/portfull-playground",
            "newIssueUrl": (
                "https://github.com/its-bzak/portfull-playground/issues/new?template=" + PLAYGROUND_ISSUE_TEMPLATE
            ),
        }

    def test_a_playground_without_a_repository_has_no_link(self) -> None:
        assert serialize_playground(playground_project(), []) is None

    def test_other_projects_never_get_their_repository_url(self) -> None:
        project = models.Project(slug="acme-bakery", name="Acme Bakery", status="on_track", is_playground=False)

        assert serialize_playground(project, [playground_repository("octo-org/website")]) is None

    def test_a_playground_with_several_repositories_uses_the_first_in_page_order(self) -> None:
        first, second = playground_repository("octo-org/first"), playground_repository("octo-org/second")

        link = serialize_playground(playground_project(), [first, second])

        assert link is not None
        assert link["repositoryUrl"] == "https://github.com/octo-org/first"


# ---------------------------------------------------------- with the database


def add_project(session: Session, **overrides: Any) -> models.Project:
    values: dict[str, Any] = {"slug": f"test-{uuid4().hex[:12]}", "name": "Test project", "status": "on_track"}
    project = models.Project(**(values | overrides))
    session.add(project)
    session.flush()
    return project


def add_repository(
    session: Session, project: models.Project, display_name: str, github_id: int, checks_state: str | None = None
) -> models.Repository:
    repository = models.Repository(
        project=project,
        github_id=github_id,
        full_name=f"octo-org/{display_name.lower().replace(' ', '-')}",
        display_name=display_name,
        checks_state=checks_state,
    )
    session.add(repository)
    session.flush()
    return repository


def add_event(
    session: Session, repository: models.Repository, occurred_at: datetime, source_key: str, title: str = "1 change saved"
) -> models.ActivityEvent:
    event = models.ActivityEvent(
        repository_id=repository.id, kind="work_saved", title=title, occurred_at=occurred_at, source_key=source_key
    )
    session.add(event)
    session.flush()
    return event


# GitHub repository IDs no real repository will have for a long time.
GITHUB_IDS = iter(range(9_000_000_000_301, 9_000_000_000_399))
DAY_START = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)


@pytest.mark.database
class TestLoadStatusPage:
    def test_unknown_slug_is_none(self, session: Session) -> None:
        assert load_status_page(session, "no-such-project") is None

    def test_written_progress_comes_back_in_order(self, session: Session) -> None:
        project = add_project(session, summary="New website")
        project.milestones.extend(
            [
                models.Milestone(position=2, title="Menu pages", state="in_progress"),
                models.Milestone(position=1, title="Design", state="done"),
            ]
        )
        # Still in the database, but the page no longer shows next steps.
        project.next_steps.append(models.NextStep(position=1, title="Connect card payments"))
        session.flush()

        page = load_status_page(session, project.slug)

        assert page is not None
        assert page["name"] == "Test project"
        assert page["summary"] == "New website"
        assert page["milestones"] == [
            {"title": "Design", "state": "done"},
            {"title": "Menu pages", "state": "in_progress"},
        ]
        assert "nextSteps" not in page
        assert page["notes"] == []
        assert page["repositories"] == []
        assert page["activity"] == []

    def test_notes_are_newest_first(self, session: Session) -> None:
        project = add_project(session)
        project.progress_notes.extend(
            [
                models.ProgressNote(body="Newest", author="octocat", created_at=datetime(2026, 12, 5, tzinfo=UTC)),
                models.ProgressNote(body="Oldest", author="Portfull", created_at=datetime(2026, 12, 1, tzinfo=UTC)),
                models.ProgressNote(body="Middle", author="octocat", created_at=datetime(2026, 12, 3, tzinfo=UTC)),
            ]
        )
        session.flush()

        page = load_status_page(session, project.slug)

        assert page is not None
        assert [note["body"] for note in page["notes"]] == ["Newest", "Middle", "Oldest"]
        assert page["notes"][0] == {
            "id": project.progress_notes[0].id,
            "body": "Newest",
            "author": "octocat",
            "createdAt": "2026-12-05T00:00:00Z",
        }

    def test_notes_are_cut_to_the_newest(self, session: Session) -> None:
        project = add_project(session)
        project.progress_notes.extend(
            models.ProgressNote(body=f"Note {day}", author="octocat", created_at=DAY_START + timedelta(days=day))
            for day in range(NOTE_LIMIT + 3)
        )
        session.flush()

        page = load_status_page(session, project.slug)

        assert page is not None
        assert len(page["notes"]) == NOTE_LIMIT
        assert page["notes"][0]["body"] == f"Note {NOTE_LIMIT + 2}"

    def test_notes_written_at_the_same_time_are_newest_stored_first(self, session: Session) -> None:
        project = add_project(session)
        for body in ("First", "Second"):
            project.progress_notes.append(models.ProgressNote(body=body, author="octocat", created_at=DAY_START))
            session.flush()

        page = load_status_page(session, project.slug)

        assert page is not None
        assert [note["body"] for note in page["notes"]] == ["Second", "First"]

    def test_another_projects_notes_are_left_out(self, session: Session) -> None:
        project, other = add_project(session), add_project(session)
        other.progress_notes.append(models.ProgressNote(body="Not ours", author="octocat", created_at=DAY_START))
        session.flush()

        page = load_status_page(session, project.slug)

        assert page is not None
        assert page["notes"] == []

    def test_repositories_are_sorted_with_their_checks(self, session: Session) -> None:
        project = add_project(session)
        add_repository(session, project, "Website", next(GITHUB_IDS), checks_state="failing")
        add_repository(session, project, "Mobile app", next(GITHUB_IDS))

        page = load_status_page(session, project.slug)

        assert page is not None
        assert page["repositories"] == [
            {"displayName": "Mobile app", "checks": None},  # null until CI reports
            {"displayName": "Website", "checks": "failing"},
        ]

    def test_activity_is_the_newest_across_the_projects_repositories(self, session: Session) -> None:
        project = add_project(session, created_at=CREATED)  # before the events, so they decide updatedAt
        website = add_repository(session, project, "Website", next(GITHUB_IDS))
        mobile_app = add_repository(session, project, "Mobile app", next(GITHUB_IDS))
        add_event(session, website, DAY_START, "a", title="Older")
        add_event(session, mobile_app, DAY_START + timedelta(hours=2), "b", title="Newest")
        add_event(session, website, DAY_START + timedelta(hours=1), "c", title="Middle")

        page = load_status_page(session, project.slug)

        assert page is not None
        assert [(item["title"], item["repository"]) for item in page["activity"]] == [
            ("Newest", "Mobile app"),
            ("Middle", "Website"),
            ("Older", "Website"),
        ]
        assert page["updatedAt"] == "2026-12-05T11:00:00Z"

    def test_activity_is_cut_to_the_newest_events(self, session: Session) -> None:
        project = add_project(session)
        website = add_repository(session, project, "Website", next(GITHUB_IDS))
        for minute in range(ACTIVITY_LIMIT + 5):
            add_event(session, website, DAY_START + timedelta(minutes=minute), f"push:{minute}")

        page = load_status_page(session, project.slug)

        assert page is not None
        assert len(page["activity"]) == ACTIVITY_LIMIT
        times = [item["occurredAt"] for item in page["activity"]]
        assert times[0] == to_json_time(DAY_START + timedelta(minutes=ACTIVITY_LIMIT + 4))
        assert times[-1] == to_json_time(DAY_START + timedelta(minutes=5))
        assert times == sorted(times, reverse=True)

    def test_events_at_the_same_time_are_newest_stored_first(self, session: Session) -> None:
        project = add_project(session)
        website = add_repository(session, project, "Website", next(GITHUB_IDS))
        first = add_event(session, website, DAY_START, "first")
        second = add_event(session, website, DAY_START, "second")

        page = load_status_page(session, project.slug)

        assert page is not None
        assert [item["id"] for item in page["activity"]] == [second.id, first.id]

    def test_another_projects_repositories_and_activity_are_left_out(self, session: Session) -> None:
        project = add_project(session)
        other = add_project(session)
        add_event(session, add_repository(session, project, "Website", next(GITHUB_IDS)), DAY_START, "ours")
        other_repository = add_repository(session, other, "Other site", next(GITHUB_IDS))
        add_event(session, other_repository, DAY_START + timedelta(hours=1), "theirs", title="Not ours")

        page = load_status_page(session, project.slug)

        assert page is not None
        assert [repository["displayName"] for repository in page["repositories"]] == ["Website"]
        assert [item["title"] for item in page["activity"]] == ["1 change saved"]

    def test_internal_fields_never_leave_the_server(self, session: Session) -> None:
        project = add_project(session)
        github_id = next(GITHUB_IDS)
        repository = add_repository(session, project, "Website", github_id)
        add_event(session, repository, DAY_START, "pull_request:42:merged")

        text = json.dumps(load_status_page(session, project.slug))

        for internal in (str(github_id), "octo-org/website", "pull_request:42:merged"):
            assert internal not in text

    def test_an_ordinary_project_shows_old_activity_and_no_playground(self, session: Session) -> None:
        project = add_project(session)
        website = add_repository(session, project, "Website", next(GITHUB_IDS))
        add_event(session, website, datetime.now(UTC) - timedelta(days=30), "old", title="A month ago")

        page = load_status_page(session, project.slug)

        assert page is not None
        assert [item["title"] for item in page["activity"]] == ["A month ago"]
        assert page["playground"] is None

    def test_a_playground_shows_only_the_last_24_hours(self, session: Session) -> None:
        project = add_project(session, is_playground=True)
        repository = add_repository(session, project, "Playground", next(GITHUB_IDS))
        now = datetime.now(UTC)
        add_event(session, repository, now - timedelta(hours=25), "old", title="Yesterday's issue")
        add_event(session, repository, now - timedelta(hours=1), "new", title="Today's issue")

        page = load_status_page(session, project.slug)

        assert page is not None
        assert [item["title"] for item in page["activity"]] == ["Today's issue"]
        assert page["playground"] == {
            "repositoryUrl": "https://github.com/octo-org/playground",
            "newIssueUrl": f"https://github.com/octo-org/playground/issues/new?template={PLAYGROUND_ISSUE_TEMPLATE}",
        }

    def test_a_playground_with_nothing_recent_still_loads(self, session: Session) -> None:
        project = add_project(session, is_playground=True)
        repository = add_repository(session, project, "Playground", next(GITHUB_IDS))
        add_event(session, repository, datetime.now(UTC) - timedelta(days=2), "old")

        page = load_status_page(session, project.slug)

        assert page is not None
        assert page["activity"] == []
        assert page["updatedAt"]  # falls back to the project's creation, so never null


@pytest.mark.database
class TestLoadLiveUpdate:
    def test_holds_the_new_activity_and_all_the_projects_repositories(self, session: Session) -> None:
        project = add_project(session)
        website = add_repository(session, project, "Website", next(GITHUB_IDS), checks_state="passing")
        add_repository(session, project, "Mobile app", next(GITHUB_IDS))
        add_repository(session, add_project(session), "Other site", next(GITHUB_IDS))
        event = add_event(session, website, DAY_START, "push:new", title="2 changes saved")

        slug, update = load_live_update(session, website.id, [event])

        assert slug == project.slug
        assert update == {
            "activity": [serialize_activity(event, "Website")],
            "repositories": [
                {"displayName": "Mobile app", "checks": None},
                {"displayName": "Website", "checks": "passing"},
            ],
        }

    def test_matches_what_the_page_loads(self, session: Session) -> None:
        # A page updated live and a page reloaded must show the same thing.
        project = add_project(session)
        website = add_repository(session, project, "Website", next(GITHUB_IDS), checks_state="failing")
        event = add_event(session, website, DAY_START, "issue:17:opened", title="Added to the list: Fix the menu")

        _, update = load_live_update(session, website.id, [event])
        page = load_status_page(session, project.slug)

        assert page is not None
        assert update["activity"] == page["activity"]
        assert update["repositories"] == page["repositories"]

    def test_a_change_of_checks_alone_has_no_activity(self, session: Session) -> None:
        project = add_project(session)
        website = add_repository(session, project, "Website", next(GITHUB_IDS), checks_state="pending")

        slug, update = load_live_update(session, website.id, [])

        assert slug == project.slug
        assert update == {"activity": [], "repositories": [{"displayName": "Website", "checks": "pending"}]}

    def test_an_unknown_repository_is_an_error(self, session: Session) -> None:
        with pytest.raises(LookupError):
            load_live_update(session, -1, [])

    def test_changed_notes_come_whole_as_the_page_loads_them(self, session: Session) -> None:
        # The whole list, so an edited or removed note needs no merging on the page.
        project = add_project(session)
        website = add_repository(session, project, "Website", next(GITHUB_IDS))
        project.progress_notes.extend(
            [
                models.ProgressNote(body="Older", author="octocat", created_at=DAY_START),
                models.ProgressNote(body="Newer", author="octocat", created_at=DAY_START + timedelta(days=1)),
            ]
        )
        other = add_project(session)
        other.progress_notes.append(models.ProgressNote(body="Not ours", author="octocat", created_at=DAY_START))
        session.flush()

        _, update = load_live_update(session, website.id, [], notes_changed=True)
        page = load_status_page(session, project.slug)

        assert page is not None
        assert [note["body"] for note in update["notes"]] == ["Newer", "Older"]
        assert update["notes"] == page["notes"]

    def test_notes_that_did_not_change_are_not_sent(self, session: Session) -> None:
        project = add_project(session)
        website = add_repository(session, project, "Website", next(GITHUB_IDS))
        project.progress_notes.append(models.ProgressNote(body="Unchanged", author="octocat", created_at=DAY_START))
        session.flush()

        _, update = load_live_update(session, website.id, [])

        assert "notes" not in update

    def test_removing_the_last_note_sends_an_empty_list(self, session: Session) -> None:
        website = add_repository(session, add_project(session), "Website", next(GITHUB_IDS))

        _, update = load_live_update(session, website.id, [], notes_changed=True)

        assert update["notes"] == []
